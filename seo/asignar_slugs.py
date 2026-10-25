# -*- coding: utf-8 -*-
"""
Tarea 2 del brief SEO: campo `slug` único para cada café publicable (URL /cafe/<slug>).

Publicable = activo y (tipo_establecimiento == "cafe" o editado_manual sin tipo).
Los slugs se calculan una vez y se guardan en Firestore; un café que ya tiene slug no se toca nunca
(una segunda corrida no cambia nada), y los nuevos esquivan todos los slugs ya tomados.

Armado:
  base      = nombre normalizado, cortado antes de " - ", " | ", "(" ("Boreal - Cafe de Especialidad" -> boreal)
  colisión  = si la base la comparten 2+ cafés o ya está tomada, todos llevan sufijo de barrio
              (cafe-martinez-belgrano); si sigue chocando, se suma la calle y altura
              (cafe-martinez-belgrano-cabildo-2000); último recurso: -2, -3...

  python seo/asignar_slugs.py                      # MODO PRUEBA: local/seo/slugs_plan.csv, no escribe
  python seo/asignar_slugs.py --escribir --limite 10
  python seo/asignar_slugs.py --escribir
"""
import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone

from clasificar_establecimientos import SALIDA, _firestore

MAX_PALABRAS = 6


# Palabras que solas no identifican a un café: si un tramo del nombre tiene solo estas
# (o barrios), se usa el tramo siguiente ("Cafe - Bar Olimpo" -> bar-olimpo).
GENERICAS = {"cafe", "cafes", "cafeteria", "bar", "coffee", "shop", "y", "e", "de", "del", "la", "el", "en",
             "especialidad", "pasteleria", "panaderia", "confiteria", "resto", "bistro", "take", "away"}


def slugify(texto, max_palabras=MAX_PALABRAS):
    s = unicodedata.normalize("NFD", str(texto or "").lower()).encode("ascii", "ignore").decode()
    s = re.sub(r"['’´`]", "", s).replace("&", " y ")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    palabras = s.split("-")[:max_palabras]
    while len(palabras) > 1 and palabras[-1] in {"y", "e", "de", "del", "la", "el", "en", "con", "x", "by"}:
        palabras.pop()   # el corte no deja "...pasteleria-y"
    return "-".join(palabras)


def base_nombre(nombre, barrios=frozenset()):
    tramos = [t for t in re.split(r"\s+[-|–—]\s+|\s*\(|\)|\s*\|", nombre or "") if slugify(t)]
    for t in tramos:
        palabras = set(slugify(t, 99).split("-"))
        if not palabras <= GENERICAS | barrios:
            return slugify(t)
    return slugify(nombre) or "cafe"


def calle(direccion):
    return slugify((direccion or "").split(",")[0])


def publicable(d):
    if d.get("activo") is not True:
        return False
    t = d.get("tipo_establecimiento")
    return t == "cafe" or (t is None and bool(d.get("editado_manual")))


def planear(docs):
    """docs: {place_id: dict}. Devuelve {place_id: (slug, motivo)} solo para los que no tienen slug."""
    barrios = frozenset(p for d in docs.values() for p in slugify(d.get("barrio"), 99).split("-") if p)
    con_slug = [d for d in docs.values() if d.get("slug")]
    tomados = {d["slug"] for d in con_slug}
    # una sucursal nueva de algo que ya tiene slug también lleva sufijo (no se queda con "boreal" a secas)
    bases_tomadas = {base_nombre(d.get("nombre"), barrios) for d in con_slug}
    nuevos = {pid: d for pid, d in docs.items() if publicable(d) and not d.get("slug")}

    por_base = defaultdict(list)
    for pid, d in nuevos.items():
        por_base[base_nombre(d.get("nombre"), barrios)].append(pid)

    plan = {}
    for base, pids in sorted(por_base.items()):
        if len(pids) == 1 and base not in tomados and base not in bases_tomadas:
            plan[pids[0]] = (base, "único")
            continue
        # colisión: todos con barrio; si dos quedan iguales, también calle y altura
        cand = {pid: f"{base}-{slugify(docs[pid].get('barrio'))}".strip("-") for pid in pids}
        conteo = defaultdict(int)
        for s in cand.values():
            conteo[s] += 1
        for pid in sorted(pids):
            s, motivo = cand[pid], "colisión: + barrio"
            if conteo[s] > 1 or s in tomados or s == base:   # s == base: barrio vacío/desconocido
                s, motivo = f"{s}-{calle(docs[pid].get('direccion'))}".strip("-"), "colisión: + barrio + calle"
            n, s0 = 2, s
            while s in tomados:
                s, n, motivo = f"{s0}-{n}", n + 1, motivo + " + número"
            tomados.add(s)
            plan[pid] = (s, motivo)
    for s, _ in plan.values():
        tomados.add(s)
    return plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--escribir", action="store_true")
    ap.add_argument("--limite", type=int)
    a = ap.parse_args()

    db = _firestore()
    docs = {s.id: s.to_dict() or {} for s in db.collection("cafes").stream()}
    plan = planear(docs)

    todos = [d["slug"] for d in docs.values() if d.get("slug")] + [s for s, _ in plan.values()]
    dup = {s for s in todos if todos.count(s) > 1}
    if dup:
        raise SystemExit(f"Slugs duplicados, no se escribe nada: {sorted(dup)[:20]}")

    filas = [{"place_id": pid, "nombre": docs[pid].get("nombre"), "barrio": docs[pid].get("barrio"),
              "direccion": docs[pid].get("direccion"), "slug": s, "motivo": m} for pid, (s, m) in plan.items()]
    filas.sort(key=lambda x: (x["motivo"] == "único", x["slug"]))
    SALIDA.mkdir(parents=True, exist_ok=True)
    with (SALIDA / "slugs_plan.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]) if filas else ["place_id"])
        w.writeheader()
        w.writerows(filas)

    ya = sum(1 for d in docs.values() if publicable(d) and d.get("slug"))
    from collections import Counter
    print("=" * 60)
    print("ESCRITURA REAL" if a.escribir else "MODO PRUEBA (no escribe nada)")
    print(f"  publicables: {ya + len(plan)} | ya tenían slug: {ya} | a asignar: {len(plan)} | duplicados: 0")
    for m, n in Counter(m for _, m in plan.values()).most_common():
        print(f"  {m}: {n}")
    print(f"  plan completo -> {SALIDA / 'slugs_plan.csv'}")
    print("=" * 60)
    if not a.escribir:
        print("Modo prueba: no se escribió nada. Para escribir: --escribir (probá primero con --limite 10).")
        return

    pids = list(plan)[:a.limite] if a.limite else list(plan)
    ahora = datetime.now(timezone.utc)
    backup = SALIDA / f"backup_slug_{ahora:%Y%m%d_%H%M%S}.json"
    backup.write_text(json.dumps({pid: docs[pid].get("slug") for pid in pids}, ensure_ascii=False), encoding="utf-8")
    print(f"Backup: {backup}")
    lote, n = db.batch(), 0
    for pid in pids:
        lote.set(db.collection("cafes").document(pid), {"slug": plan[pid][0]}, merge=True)
        n += 1
        if n % 400 == 0:
            lote.commit()
            lote = db.batch()
    lote.commit()
    print(f"{n} escritos.")


if __name__ == "__main__":
    main()
