# -*- coding: utf-8 -*-
"""
Tarea 1 del brief SEO: clasificar cada lugar como cafe / bar / restaurante / otro.

Las páginas SEO solo publican tipo_establecimiento == "cafe". El filtro por nombre no sirve
("café bar" es muy común y casi siempre es un café), así que decide un LLM (Haiku 5.5) a partir
del nombre, el resumen editorial de Google (si hay) y una muestra de reseñas.
Firestore no guarda los "types" de Google, así que no se usan.

Pasos (cada uno se puede re-correr; todo lo generado queda en local/seo/, fuera del repo):
  python seo/clasificar_establecimientos.py snapshot   -> local/seo/firestore_cafes.json (lee Firestore 1 vez)
  python seo/clasificar_establecimientos.py estimar    -> count_tokens (gratis) y costo estimado de todo
  python seo/clasificar_establecimientos.py prueba [--n 40] [--max-usd 0.5]
                                                       -> corrida sincrónica sobre una muestra (dudosos por nombre
                                                          + al azar), cache en local/seo/clasif_prueba.jsonl
  python seo/clasificar_establecimientos.py lanzar     -> Batch API (-50%) sobre toda la base
  python seo/clasificar_establecimientos.py estado
  python seo/clasificar_establecimientos.py bajar      -> local/seo/clasif_crudo.jsonl
  python seo/clasificar_establecimientos.py reporte    -> local/seo/clasif_resultado.json + clasif_revision.csv
                                                          (baja confianza y todo lo que no es café)
  python seo/clasificar_establecimientos.py segunda_lanzar | segunda_estado | segunda_bajar
                                                       -> segunda pasada con Sonnet 5.5 (Batch) sobre los no-café de
                                                          confianza media/baja y los de especialidad que salieron
                                                          no-café, con criterio explícito de bar porteño y especialidad
  python seo/clasificar_establecimientos.py diff       -> local/seo/clasif_diff.csv y clasif_final.json
                                                          (la segunda pasada pisa a la primera donde corrió)
  python seo/clasificar_establecimientos.py subir [--escribir] [--limite N]
                                                       -> MODO PRUEBA por defecto; con --escribir hace backup y
                                                          set(merge=True). Nunca toca docs con editado_manual.

Las páginas tratan a los editado_manual sin clasificar como café (los curó Lucas a mano).
"""
import argparse
import csv
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
LOCAL = RAIZ / "local"
SALIDA = LOCAL / "seo"
PATH_CRED = LOCAL / "serviceAccountKey.json"
PATH_RES = LOCAL / "reseñas_consolidadas4.xlsx"
PATH_SNAPSHOT = SALIDA / "firestore_cafes.json"

MODELO = "claude-haiku-5-5"
EFFORT = "low"
MAX_TOKENS = 4000
PRECIO = (0.10, 0.50)          # USD por millón (input, output)
PRECIO_BATCH = (0.05, 0.25)    # Batch API: 50%
SALIDA_SUPUESTA = 600          # tokens de salida por café (JSON corto + thinking low); se mide en la prueba

MIN_CHARS = 30
MAX_RESEÑAS = 15
MAX_CHARS_RESEÑA = 500
TIPOS = ("cafe", "bar", "restaurante", "otro")
CONFIANZAS = ("alta", "media", "baja")
TIPO_MODELO = f"{MODELO} effort {EFFORT}"

SYSTEM_PROMPT = """Clasificás locales gastronómicos de Buenos Aires para un directorio de cafeterías.
Decidí qué es el lugar para la gente que va, según las reseñas: no te guíes solo por el nombre
("café bar", "bar notable", "confitería" suelen ser cafés).

Tipos:
- cafe: la gente va sobre todo a tomar café, desayunar, merendar o brunchear, aunque también
  sirvan almuerzo o alcohol. Incluye cafeterías de especialidad, cafés de barrio, cafés notables,
  confiterías, y panaderías o pastelerías donde se toma café en el lugar.
- bar: el centro es el alcohol o la noche (cervecería, bar de tragos, vermutería, pub).
- restaurante: el centro son almuerzos o cenas de platos (bodegón, parrilla, pizzería, cantina,
  restaurante, bistró de cena).
- otro: no es un lugar para consumir en el local o no es gastronómico (tostador o tienda sin
  mesas, heladería, almacén, kiosco, supermercado, hotel, club, oficina, buffet de institución).

Confianza:
- alta: las reseñas lo dejan claro.
- media: hay señales mezcladas, pero una pesa más.
- baja: pocas reseñas, reseñas que no describen el lugar, o mitad y mitad.

Respondé SOLO con un JSON, sin texto alrededor:
{"tipo": "cafe|bar|restaurante|otro", "confianza": "alta|media|baja", "motivo": "una frase corta, en tus palabras, sin citar reseñas"}"""


# ---------------------------------------------------------------- datos
def _firestore():
    import firebase_admin
    from firebase_admin import credentials, firestore
    if not firebase_admin._apps:
        firebase_admin.initialize_app(credentials.Certificate(str(PATH_CRED)))
    return firestore.client()


def snapshot(refrescar=False):
    if PATH_SNAPSHOT.exists() and not refrescar:
        return json.loads(PATH_SNAPSHOT.read_text(encoding="utf-8"))
    campos = ["nombre", "barrio", "direccion", "activo", "editado_manual", "especialidad",
              "resumen_editorial_google", "cantidad_reviews", "tipo_establecimiento", "tipo_confianza"]
    snap = {}
    for s in _firestore().collection("cafes").stream():
        d = s.to_dict() or {}
        if d.get("activo") is True:
            snap[s.id] = {c: d.get(c) for c in campos}
    SALIDA.mkdir(parents=True, exist_ok=True)
    PATH_SNAPSHOT.write_text(json.dumps(snap, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"Snapshot: {len(snap)} cafés activos -> {PATH_SNAPSHOT}")
    return snap


def reseñas_por_cafe():
    import pandas as pd
    df = pd.read_excel(PATH_RES, sheet_name="reseñas_long")
    df["reseña"] = df["reseña"].fillna("").astype(str).str.strip()
    df = df[df["reseña"].str.len() > MIN_CHARS]
    return {pid: g["reseña"].tolist() for pid, g in df.groupby("ID Place")}


def universo():
    """Todos los activos. Los editado_manual se clasifican igual (sirve para el reporte),
    pero 'subir' nunca los escribe."""
    snap = snapshot()
    res = reseñas_por_cafe()
    return [{"place_id": pid, **d, "reseñas": res.get(pid, [])} for pid, d in snap.items()]


def armar_prompt(cafe):
    reseñas = sorted(cafe["reseñas"], key=len, reverse=True)[:MAX_RESEÑAS]   # las más descriptivas
    texto = "\n".join(f"{i}. {r[:MAX_CHARS_RESEÑA]}" for i, r in enumerate(reseñas, 1)) or "(sin reseñas)"
    partes = [f"Nombre: {cafe.get('nombre') or 'Desconocido'}",
              f"Barrio: {cafe.get('barrio') or 'Desconocido'}"]
    if cafe.get("resumen_editorial_google"):
        partes.append(f"Resumen de Google: {cafe['resumen_editorial_google']}")
    partes.append(f"Reseñas ({len(reseñas)} de {len(cafe['reseñas'])}):\n{texto}")
    return "\n".join(partes)


def parsear(texto):
    texto = re.sub(r"^```(json)?|```$", "", texto.strip()).strip()
    r = json.loads(texto)
    if r.get("tipo") not in TIPOS or r.get("confianza") not in CONFIANZAS:
        raise ValueError(f"valores fuera de esquema: {r}")
    return {"tipo": r["tipo"], "confianza": r["confianza"], "motivo": str(r.get("motivo", ""))[:300]}


# ---------------------------------------------------------------- API
def api_key():
    """ANTHROPIC_API_KEY del proceso; si no está, la del usuario de Windows. Nunca se escribe en disco."""
    k = os.getenv("ANTHROPIC_API_KEY")
    if not k and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as h:
                k = winreg.QueryValueEx(h, "ANTHROPIC_API_KEY")[0]
        except OSError:
            k = None
    if not k:
        raise SystemExit("Falta ANTHROPIC_API_KEY")
    return k


def cliente():
    import anthropic
    return anthropic.Anthropic(api_key=api_key(), max_retries=4)


def _params(cafe):
    return dict(model=MODELO, max_tokens=MAX_TOKENS, system=SYSTEM_PROMPT,
                output_config={"effort": EFFORT},
                messages=[{"role": "user", "content": armar_prompt(cafe)}])


def estimar():
    c = cliente()
    cafes = universo()
    muestra = random.Random(7).sample(cafes, min(300, len(cafes)))   # extrapola: 2.800 llamadas tardan
    print(f"{len(cafes)} cafés activos. Contando tokens de {len(muestra)} (count_tokens no se cobra)...")
    tok_m = 0
    for cafe in muestra:
        p = _params(cafe)
        tok_m += c.messages.count_tokens(model=p["model"], system=p["system"], messages=p["messages"]).input_tokens
    tok = round(tok_m / len(muestra) * len(cafes))
    out = SALIDA_SUPUESTA * len(cafes)
    usd_batch = (tok * PRECIO_BATCH[0] + out * PRECIO_BATCH[1]) / 1e6
    usd_sync = (tok * PRECIO[0] + out * PRECIO[1]) / 1e6
    print(f"  input {tok:,} tok ({tok // len(cafes):,} por café) | salida supuesta {out:,} tok")
    print(f"  Batch API: ~USD {usd_batch:.2f}   (sincrónico sería ~USD {usd_sync:.2f})")


def prueba(n=40, max_usd=0.5, semilla=7):
    """Muestra: la mitad con nombres dudosos (bar, resto, bodegón...) y la mitad al azar."""
    dudoso = re.compile(r"bodeg|restaur|parrill|pizz|\bbar\b|cervec|bistr|cantina|resto|helader|"
                        r"panader|confiter|buffet|club|hotel|almac|notable|vermu|pub\b|tostad", re.I)
    rnd = random.Random(semilla)
    cafes = sorted(universo(), key=lambda x: x["place_id"])
    dud = [x for x in cafes if dudoso.search(x.get("nombre") or "")]
    resto = [x for x in cafes if x not in dud]
    muestra = rnd.sample(dud, min(n // 2, len(dud)))
    muestra += rnd.sample(resto, n - len(muestra))

    c = cliente()
    import anthropic
    crudo = SALIDA / "clasif_prueba.jsonl"
    hechos = {}
    if crudo.exists():
        for l in crudo.read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            hechos[r["place_id"]] = r
    gastado = sum(r.get("usd", 0) for r in hechos.values())
    with crudo.open("a", encoding="utf-8") as f:
        for cafe in muestra:
            if hechos.get(cafe["place_id"], {}).get("ok"):
                continue
            if gastado >= max_usd:
                print(f"STOP: gastado USD {gastado:.3f} >= tope USD {max_usd:.2f}")
                break
            reg = {"place_id": cafe["place_id"], "ok": False}
            t0 = time.time()
            try:
                resp = c.messages.create(**_params(cafe))
                u = resp.usage.to_dict()
                reg.update(usage=u, stop=resp.stop_reason, seg=round(time.time() - t0, 1),
                           usd=(u["input_tokens"] * PRECIO[0] + u["output_tokens"] * PRECIO[1]) / 1e6)
                reg.update(parsear("".join(b.text for b in resp.content if b.type == "text")), ok=True)
            except (anthropic.BadRequestError, ValueError) as e:
                reg["error"] = str(e)[:300]
            gastado += reg.get("usd", 0)
            hechos[cafe["place_id"]] = reg
            f.write(json.dumps(reg, ensure_ascii=False) + "\n")
            f.flush()

    print(f"\nPrueba: {len(muestra)} cafés | gastado USD {gastado:.4f}")
    ok = [hechos[x["place_id"]] for x in muestra if hechos.get(x["place_id"], {}).get("ok")]
    if ok:
        prom_out = sum(r["usage"]["output_tokens"] for r in ok) / len(ok)
        prom_in = sum(r["usage"]["input_tokens"] for r in ok) / len(ok)
        print(f"  promedio por café: input {prom_in:.0f} tok, salida {prom_out:.0f} tok")
    for cafe in sorted(muestra, key=lambda x: (hechos.get(x["place_id"], {}).get("tipo", "~"), x.get("nombre") or "")):
        r = hechos.get(cafe["place_id"], {})
        marca = "D" if cafe in dud else " "
        print(f"  {marca} {r.get('tipo', 'ERROR'):11} {r.get('confianza', ''):5}  {(cafe.get('nombre') or '')[:34]:34} "
              f"({len(cafe['reseñas']):2d} res) {r.get('motivo') or r.get('error', '')}")
    print("  (D = nombre dudoso)")


# ---------------------------------------------------------------- batch
def lanzar():
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request
    if (SALIDA / "clasif_batch.json").exists():
        raise SystemExit("Ya hay un batch lanzado (local/seo/clasif_batch.json). Usá 'estado' o 'bajar'.")
    cafes = universo()
    reqs = [Request(custom_id=x["place_id"], params=MessageCreateParamsNonStreaming(**_params(x))) for x in cafes]
    b = cliente().messages.batches.create(requests=reqs)
    (SALIDA / "clasif_batch.json").write_text(json.dumps({"id": b.id, "n": len(reqs)}), encoding="utf-8")
    print(f"Batch creado: {b.id} ({len(reqs)} requests)")


def estado():
    b = cliente().messages.batches.retrieve(json.loads((SALIDA / "clasif_batch.json").read_text())["id"])
    print(b.id, b.processing_status, b.request_counts.to_dict())


def bajar():
    c = cliente()
    b = c.messages.batches.retrieve(json.loads((SALIDA / "clasif_batch.json").read_text())["id"])
    if b.processing_status != "ended":
        raise SystemExit(f"Todavía no terminó ({b.processing_status})")
    regs = []
    for res in c.messages.batches.results(b.id):
        reg = {"place_id": res.custom_id, "ok": False}
        if res.result.type == "succeeded":
            msg = res.result.message
            u = msg.usage.to_dict()
            reg.update(usage=u, stop=msg.stop_reason,
                       usd=(u["input_tokens"] * PRECIO_BATCH[0] + u["output_tokens"] * PRECIO_BATCH[1]) / 1e6)
            try:
                reg.update(parsear("".join(bl.text for bl in msg.content if bl.type == "text")), ok=True)
            except ValueError as e:   # JSONDecodeError es ValueError
                reg["error"] = str(e)[:300]
        else:
            reg["error"] = res.result.type
        regs.append(reg)
    (SALIDA / "clasif_crudo.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in regs),
                                               encoding="utf-8")
    print(f"{sum(r['ok'] for r in regs)} ok, {sum(not r['ok'] for r in regs)} fallidos, "
          f"USD {sum(r.get('usd', 0) for r in regs):.2f}")


def reporte():
    snap = snapshot()
    regs = [json.loads(l) for l in (SALIDA / "clasif_crudo.jsonl").read_text(encoding="utf-8").splitlines()]
    resultado = {r["place_id"]: {k: r[k] for k in ("tipo", "confianza", "motivo")} for r in regs if r["ok"]}
    (SALIDA / "clasif_resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    filas = []
    for r in regs:
        d = snap.get(r["place_id"], {})
        if r["ok"] and r["tipo"] == "cafe" and r["confianza"] != "baja":
            continue
        filas.append({"place_id": r["place_id"], "nombre": d.get("nombre"), "barrio": d.get("barrio"),
                      "tipo": r.get("tipo", "ERROR"), "confianza": r.get("confianza", ""),
                      "motivo": r.get("motivo") or r.get("error", ""),
                      "editado_manual": bool(d.get("editado_manual")),
                      "maps": f"https://www.google.com/maps/place/?q=place_id:{r['place_id']}"})
    orden = {"baja": 0, "media": 1, "alta": 2, "": 3}
    filas.sort(key=lambda x: (x["tipo"] == "cafe", orden[x["confianza"]], x["nombre"] or ""))
    with (SALIDA / "clasif_revision.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    from collections import Counter
    print("Tipos:", dict(Counter(v["tipo"] for v in resultado.values())))
    print("Confianza:", dict(Counter(v["confianza"] for v in resultado.values())))
    print(f"A revisar: {len(filas)} filas -> {SALIDA / 'clasif_revision.csv'}")


# ---------------------------------------------------------------- segunda pasada
MODELO_2 = "claude-sonnet-5-5"
EFFORT_2 = "low"
PRECIO_BATCH_2 = (1.00, 5.00)   # Sonnet 5.5 con Batch API (50% de 2.00 / 10.00)

SYSTEM_PROMPT_2 = SYSTEM_PROMPT.replace("Confianza:", """Criterios que pesan más que lo anterior:
- Café porteño de barrio, bar notable o "café bar" donde la gente va a tomar café, cortado o café
  con leche con medialunas o tostados es cafe, aunque también sirva minutas, menú del día,
  almuerzo o cerveza. Solo es restaurante si casi nadie lo menciona por el café o la merienda.
- Un café de especialidad que además sirve almuerzo, brunch o platos es cafe. Si viene marcado
  como café de especialidad en el directorio, tomalo como señal fuerte de cafe.
- Un local al paso o de takeaway donde se compra café para tomar es cafe aunque tenga pocas mesas.
- Panadería, pastelería o heladería es cafe solo si las reseñas muestran que la gente se queda a
  tomar café; si el café es secundario, es otro.

Confianza:""", 1)


def _candidatos_2():
    snap = snapshot()
    res1 = json.loads((SALIDA / "clasif_resultado.json").read_text(encoding="utf-8"))
    return {pid for pid, r in res1.items() if r["tipo"] != "cafe"
            and (r["confianza"] != "alta" or snap.get(pid, {}).get("especialidad"))}


def _params_2(cafe):
    p = _params(cafe)
    p.update(model=MODELO_2, system=SYSTEM_PROMPT_2, output_config={"effort": EFFORT_2})
    if cafe.get("especialidad"):
        p["messages"][0]["content"] += "\nMarcado como café de especialidad en el directorio: sí"
    return p


def segunda_lanzar():
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request
    if (SALIDA / "clasif_batch2.json").exists():
        raise SystemExit("Ya hay una segunda pasada lanzada (local/seo/clasif_batch2.json).")
    ids = _candidatos_2()
    cafes = [x for x in universo() if x["place_id"] in ids]
    reqs = [Request(custom_id=x["place_id"], params=MessageCreateParamsNonStreaming(**_params_2(x))) for x in cafes]
    b = cliente().messages.batches.create(requests=reqs)
    (SALIDA / "clasif_batch2.json").write_text(json.dumps({"id": b.id, "n": len(reqs)}), encoding="utf-8")
    print(f"Batch creado: {b.id} ({len(reqs)} requests)")


def segunda_estado():
    b = cliente().messages.batches.retrieve(json.loads((SALIDA / "clasif_batch2.json").read_text())["id"])
    print(b.id, b.processing_status, b.request_counts.to_dict())


def segunda_bajar():
    c = cliente()
    b = c.messages.batches.retrieve(json.loads((SALIDA / "clasif_batch2.json").read_text())["id"])
    if b.processing_status != "ended":
        raise SystemExit(f"Todavía no terminó ({b.processing_status})")
    regs = []
    for res in c.messages.batches.results(b.id):
        reg = {"place_id": res.custom_id, "ok": False}
        if res.result.type == "succeeded":
            msg = res.result.message
            u = msg.usage.to_dict()
            reg.update(usage=u, stop=msg.stop_reason,
                       usd=(u["input_tokens"] * PRECIO_BATCH_2[0] + u["output_tokens"] * PRECIO_BATCH_2[1]) / 1e6)
            try:
                reg.update(parsear("".join(bl.text for bl in msg.content if bl.type == "text")), ok=True)
            except ValueError as e:
                reg["error"] = str(e)[:300]
        else:
            reg["error"] = res.result.type
        regs.append(reg)
    (SALIDA / "clasif_crudo2.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in regs),
                                                encoding="utf-8")
    print(f"{sum(r['ok'] for r in regs)} ok, {sum(not r['ok'] for r in regs)} fallidos, "
          f"USD {sum(r.get('usd', 0) for r in regs):.2f}")


# Decididos por Lucas (25/10/2026) después de ver el diff. Además, todo café marcado
# especialidad == True queda como cafe sin importar lo que diga el modelo.
OVERRIDES_CAFE = {
    "ChIJMRcGRP_KvJUR0XxDkTyYQ7Q": "Café Margot: bar notable de Boedo",
}


def diff():
    snap = snapshot()
    res1 = json.loads((SALIDA / "clasif_resultado.json").read_text(encoding="utf-8"))
    regs2 = [json.loads(l) for l in (SALIDA / "clasif_crudo2.jsonl").read_text(encoding="utf-8").splitlines()]
    res2 = {r["place_id"]: {k: r[k] for k in ("tipo", "confianza", "motivo")} for r in regs2 if r["ok"]}
    final = {pid: dict(r, ronda=1, modelo=TIPO_MODELO) for pid, r in res1.items()}
    for pid, r in res2.items():
        final[pid] = dict(r, ronda=2, modelo=f"{MODELO_2} effort {EFFORT_2}")
    for pid, r in final.items():
        if r["tipo"] != "cafe" and (pid in OVERRIDES_CAFE or snap.get(pid, {}).get("especialidad")):
            motivo = OVERRIDES_CAFE.get(pid, "marcado como café de especialidad")
            final[pid] = {"tipo": "cafe", "confianza": "alta", "motivo": f"override manual: {motivo}",
                          "ronda": "manual", "modelo": "manual"}
            print(f"  override -> cafe: {snap.get(pid, {}).get('nombre')} (antes {r['tipo']})")
    (SALIDA / "clasif_final.json").write_text(json.dumps(final, ensure_ascii=False, indent=1), encoding="utf-8")
    filas = []
    for pid, r2 in res2.items():
        r1, d = res1[pid], snap.get(pid, {})
        filas.append({"place_id": pid, "nombre": d.get("nombre"), "barrio": d.get("barrio"),
                      "especialidad": bool(d.get("especialidad")),
                      "antes": f"{r1['tipo']} ({r1['confianza']})", "despues": f"{r2['tipo']} ({r2['confianza']})",
                      "cambio": r1["tipo"] != r2["tipo"], "motivo_sonnet": r2["motivo"],
                      "maps": f"https://www.google.com/maps/place/?q=place_id:{pid}"})
    filas.sort(key=lambda x: (not x["cambio"], x["despues"], x["nombre"] or ""))
    with (SALIDA / "clasif_diff.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    from collections import Counter
    print("Transiciones:", dict(Counter(f"{res1[p]['tipo']} -> {r['tipo']}" for p, r in res2.items())))
    print("Final:", dict(Counter(v["tipo"] for v in final.values())))
    print(f"Diff: {len(filas)} filas ({sum(x['cambio'] for x in filas)} cambian) -> {SALIDA / 'clasif_diff.csv'}")


def subir(escribir=False, limite=None):
    final = SALIDA / "clasif_final.json"   # si hubo segunda pasada, manda esa
    resultado = json.loads((final if final.exists() else SALIDA / "clasif_resultado.json").read_text(encoding="utf-8"))
    db = _firestore()
    actuales = {s.id: s.to_dict() or {} for s in db.collection("cafes").stream()}
    plan, salteados = [], {"no existe": [], "no activo": [], "editado_manual": []}
    for pid in resultado:
        d = actuales.get(pid)
        if d is None:
            salteados["no existe"].append(pid)
        elif d.get("activo") is not True:
            salteados["no activo"].append(pid)
        elif d.get("editado_manual"):
            salteados["editado_manual"].append(pid)
        else:
            plan.append(pid)
    if limite:
        plan = plan[:limite]
    print("=" * 60)
    print("ESCRITURA REAL" if escribir else "MODO PRUEBA (no escribe nada)")
    print(f"  a escribir: {len(plan)} | campos: tipo_establecimiento, tipo_confianza, tipo_motivo, "
          f"tipo_modelo, tipo_generado (merge=True)")
    for k, v in salteados.items():
        print(f"  salteados por {k}: {len(v)}")
    print("=" * 60)
    if not escribir:
        print("Modo prueba: no se escribió nada. Para escribir: --escribir (probá primero con --limite 10).")
        return
    ahora = datetime.now(timezone.utc)
    campos = ("tipo_establecimiento", "tipo_confianza", "tipo_motivo", "tipo_modelo", "tipo_generado")
    backup = SALIDA / f"backup_tipo_{ahora:%Y%m%d_%H%M%S}.json"
    backup.write_text(json.dumps({pid: {k: actuales[pid].get(k) for k in campos} for pid in plan},
                                 ensure_ascii=False, default=str), encoding="utf-8")
    print(f"Backup: {backup}")
    lote, n = db.batch(), 0
    for pid in plan:
        r = resultado[pid]
        lote.set(db.collection("cafes").document(pid), {
            "tipo_establecimiento": r["tipo"], "tipo_confianza": r["confianza"], "tipo_motivo": r["motivo"],
            "tipo_modelo": r.get("modelo", TIPO_MODELO), "tipo_generado": ahora.isoformat()}, merge=True)
        n += 1
        if n % 400 == 0:
            lote.commit()
            lote = db.batch()
    lote.commit()
    print(f"{n} escritos.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("paso", choices=["snapshot", "estimar", "prueba", "lanzar", "estado", "bajar", "reporte",
                                     "segunda_lanzar", "segunda_estado", "segunda_bajar", "diff", "subir"])
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--max-usd", type=float, default=0.5)
    ap.add_argument("--escribir", action="store_true")
    ap.add_argument("--limite", type=int)
    a = ap.parse_args()
    SALIDA.mkdir(parents=True, exist_ok=True)
    if a.paso == "snapshot":
        snapshot(refrescar=True)
    elif a.paso == "prueba":
        prueba(a.n, a.max_usd)
    elif a.paso == "subir":
        subir(a.escribir, a.limite)
    else:
        globals()[a.paso]()
