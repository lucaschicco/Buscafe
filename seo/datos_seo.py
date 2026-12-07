# -*- coding: utf-8 -*-
"""
Datos y cifras de las páginas SEO. Todo número que aparece en una página sale de acá (Python),
nunca del LLM.

  cargar()                -> cafés (Firestore) + reseñas (Excel), con cache en local/seo/
  seleccionar_categoria() -> cafés con evidencia directa, sección, cifras y orden bayesiano
  datos_barrio()          -> cafés del barrio, cifras agregadas y comparación con la ciudad
  atributos_ficha()       -> atributos de un café con cifra "en X de N reseñas"
"""
import json
import pickle
import re
import sys
import unicodedata
from collections import Counter
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
SALIDA = RAIZ / "local" / "seo"
PATH_RES = RAIZ / "local" / "reseñas_consolidadas5.xlsx"
PATH_CAFES = SALIDA / "cafes_completo.json"
PATH_CACHE_RES = SALIDA / "resenas_cache.pkl"

sys.path.insert(0, str(RAIZ))
from buscador_motor import BAYES_C, BAYES_M   # mismos parámetros que el motor (no se modifica)

A_BAYES = 20       # peso del prior: con 10, un café con 2 de 5 reseñas le ganaba a uno con 6 de 23
MIN_CHARS = 30
CAMPOS_FS = ("nombre", "barrio", "direccion", "slug", "tags", "especialidad", "tipo_establecimiento",
             "tipo_confianza", "editado_manual", "latitud", "longitud", "rating", "cantidad_reviews",
             "horarios", "sitio_web", "es_cadena", "activo", "baja_motivo", "redirige_a", "cerrado")


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "").lower()).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s)


def dedup(reseñas):
    """La misma reseña a veces está guardada dos veces (con un typo de diferencia)."""
    vistas, out = set(), []
    for r in reseñas:
        k = re.sub(r"\W+", "", norm(r))[:60]
        if k not in vistas:
            vistas.add(k)
            out.append(r)
    return out


# ---------------------------------------------------------------- carga
def cargar(refrescar=False):
    """Devuelve (cafes, todos, fecha_resenas, reseñas_por_id).
    cafes: publicables para SEO (activos, tipo café o editado_manual, confianza no baja, con slug)
    todos: todos los docs (para 410/301 de páginas que existían)."""
    if refrescar or not PATH_CAFES.exists():
        sys.path.insert(0, str(AQUI))
        from clasificar_establecimientos import _firestore
        docs = {s.id: {k: (s.to_dict() or {}).get(k) for k in CAMPOS_FS}
                for s in _firestore().collection("cafes").stream()}
        SALIDA.mkdir(parents=True, exist_ok=True)
        PATH_CAFES.write_text(json.dumps(docs, ensure_ascii=False, default=str), encoding="utf-8")
    todos = json.loads(PATH_CAFES.read_text(encoding="utf-8"))
    res, fecha_res = _reseñas()

    cafes = {pid: armar_cafe(pid, d, res) for pid, d in todos.items() if publicable_seo(d)}
    return cafes, todos, fecha_res, res


def armar_cafe(pid, d, res):
    nombre = d.get("nombre") or ""
    v, R = d.get("cantidad_reviews") or 0, d.get("rating") or 0
    return dict(d, id=pid, nombre=re.sub(r"\s*\(cerrado\)\s*", " ", nombre, flags=re.I).strip(),
                cerrado=bool(d.get("cerrado")) or "(cerrado)" in nombre.lower(), reseñas=dedup(res.get(pid, [])),
                score_bayes=(v / (v + BAYES_M)) * R + (BAYES_M / (v + BAYES_M)) * BAYES_C)


def publicable_seo(d):
    if d.get("activo") is not True or not d.get("slug"):
        return False
    t = d.get("tipo_establecimiento")
    if t is None:
        return bool(d.get("editado_manual"))
    return t == "cafe" and d.get("tipo_confianza") != "baja"   # confianza baja: afuera hasta revisarlos


def _reseñas():
    """Reseñas por café desde el Excel, cacheadas por fecha de modificación del archivo."""
    mtime = PATH_RES.stat().st_mtime
    if PATH_CACHE_RES.exists():
        c = pickle.loads(PATH_CACHE_RES.read_bytes())
        if c.get("mtime") == mtime:
            return c["res"], c["fecha"]
    import pandas as pd
    df = pd.read_excel(PATH_RES, sheet_name="reseñas_long")
    df["reseña"] = df["reseña"].fillna("").astype(str).str.strip()
    fecha = str(pd.to_datetime(df["fecha_captura"], errors="coerce").max().date())
    df = df[df["reseña"].str.len() > MIN_CHARS]
    res = {pid: g["reseña"].tolist() for pid, g in df.groupby("ID Place")}
    PATH_CACHE_RES.write_bytes(pickle.dumps({"mtime": mtime, "res": res, "fecha": fecha}))
    return res, fecha


# ---------------------------------------------------------------- evidencia
def evidencia(cafe, directas, alertas=""):
    """(índices de reseñas con evidencia sin alerta, cantidad de reseñas con alerta)"""
    ev, al = [], 0
    for i, r in enumerate(cafe["reseñas"]):
        t = norm(r)
        tiene_alerta = bool(alertas) and re.search(alertas, t) is not None
        al += tiene_alerta
        if re.search(directas, t) and not tiene_alerta:
            ev.append(i)
    return ev, al


def _cuenta(cafe, patron):
    return sum(1 for r in cafe["reseñas"] if re.search(patron, norm(r)))


def seleccionar_categoria(cfg, cafes):
    """Devuelve la lista ordenada de incluidos: dict(cafe, seccion, ev, k, n, alertas, extras, score)."""
    excl = cfg.get("excluir_si")
    incluidos = []
    for pid, c in cafes.items():
        if pid in (cfg.get("exclusiones") or []) or not c["reseñas"]:
            continue
        if excl and _cuenta(c, excl["patron"]) >= excl["min"] and not (
                excl.get("salvo") and _cuenta(c, excl["salvo"]["patron"]) >= excl["salvo"]["min"]):
            continue
        por_sec = {}
        for s in cfg["secciones"]:
            ev, al = evidencia(c, s["directas"], cfg.get("alertas", ""))
            por_sec[s["id"]] = (ev, al)
        # una reseña puede contar para varias secciones; la inclusión mira el total de reseñas distintas
        todas = sorted({i for ev, _ in por_sec.values() for i in ev})
        alertas = max(al for _, al in por_sec.values())
        if len(todas) < cfg["min_resenas"] or alertas >= len(todas):
            continue
        orden = [s["id"] for s in cfg["secciones"]]
        incluidos.append({"cafe": c, "por_seccion": {k: len(v[0]) for k, v in por_sec.items()},
                          "ev": todas, "k": len(todas), "n": len(c["reseñas"]), "alertas": alertas,
                          "seccion": max(orden, key=lambda s: (len(por_sec[s][0]), -orden.index(s))),
                          "extras": {k: sum(1 for r in c["reseñas"] if re.search(p, norm(r))
                                            and not (cfg.get("alertas") and re.search(cfg["alertas"], norm(r))))
                                     for k, p in (cfg.get("extras") or {}).items()}})
    _disolver_secciones(cfg, incluidos)
    _ordenar(incluidos)
    return incluidos


def _disolver_secciones(cfg, incluidos):
    """Una sección con menos de min_por_seccion cafés no se muestra: sus cafés van a la sección
    (con cafés suficientes) donde tienen más evidencia."""
    minimo = cfg.get("min_por_seccion", 1)
    orden = [s["id"] for s in cfg["secciones"]]
    while True:
        cuenta = Counter(x["seccion"] for x in incluidos)
        flojas = [s for s in orden if 0 < cuenta[s] < minimo]
        if not flojas:
            return
        validas = [s for s in orden if cuenta[s] >= minimo]
        if not validas:
            return
        for x in incluidos:
            if x["seccion"] == flojas[0]:
                x["seccion"] = max(validas, key=lambda s: (x["por_seccion"][s], -orden.index(s)))


def _ordenar(incluidos):
    if not incluidos:
        return
    p0 = sum(x["k"] / x["n"] for x in incluidos) / len(incluidos)
    for x in incluidos:
        x["score"] = (x["k"] + A_BAYES * p0) / (x["n"] + A_BAYES)
    incluidos.sort(key=lambda x: (-x["score"], -x["cafe"]["score_bayes"], x["cafe"]["nombre"]))


# ---------------------------------------------------------------- barrio
def datos_barrio(cfg, cafes, selecciones):
    """selecciones: {slug_categoria: lista de incluidos}. Cifras del barrio y contra la ciudad."""
    del_barrio = sorted((c for c in cafes.values() if c.get("barrio") == cfg["nombre"]),
                        key=lambda c: (-c["score_bayes"], c["nombre"]))
    n, n_ciudad = len(del_barrio), len(cafes)
    esp = sum(1 for c in del_barrio if c.get("especialidad"))
    esp_ciudad = sum(1 for c in cafes.values() if c.get("especialidad"))
    productos = Counter()
    for c in del_barrio:
        t = c.get("tags") or {}
        nombres = {norm(h.get("producto")) for h in t.get("productos_hero") or []} | \
                  {norm(p) for p in t.get("productos_destacados") or []}
        productos.update(p for p in nombres if p and p not in GENERICOS)
    cats = {}
    for slug, inc in selecciones.items():
        aca = [x for x in inc if x["cafe"].get("barrio") == cfg["nombre"]]
        cats[slug] = {"n": len(aca), "pct": len(aca) / n if n else 0,
                      "pct_ciudad": len(inc) / n_ciudad if n_ciudad else 0, "cafes": aca}
    return {"cafes": del_barrio, "n": n, "esp": esp, "pct_esp": esp / n if n else 0,
            "pct_esp_ciudad": esp_ciudad / n_ciudad if n_ciudad else 0,
            "productos": productos.most_common(6), "categorias": cats,
            "pct_ciudad": n / n_ciudad if n_ciudad else 0}


GENERICOS = {"cafe", "el cafe", "cafes", "cafecito", "coffee", "cafe de especialidad", "cafe de calidad",
             "cafe rico", "el cafe de especialidad", "comida", "torta", "tortas", "pasteleria"}

# ---------------------------------------------------------------- ficha
STOP = {"de", "del", "la", "el", "los", "las", "con", "para", "y", "en", "un", "una", "muy", "sin", "por", "al",
        "o", "a", "que", "se", "su", "sus", "buen", "buena", "rico", "rica", "ricos", "ricas", "lugar"}


def _patron_item(texto):
    """'mesas exteriores' -> reseña que tenga 'mesa' y 'exterior' (raíz sin plural)."""
    palabras = [w for w in re.findall(r"[a-z0-9]+", norm(texto)) if len(w) >= 4 and w not in STOP]
    raices = [re.sub(r"(es|s)$", "", w) if len(w) > 5 else w for w in palabras][:3]
    return raices


def contar_item(cafe, texto):
    raices = _patron_item(texto)
    if not raices:
        return 0
    return sum(1 for r in cafe["reseñas"] if all(re.search(r"\b" + re.escape(x), norm(r)) for x in raices))


def atributos_ficha(cafe):
    """Atributos de los tags con cifra calculada sobre las reseñas (>= 2 para mostrarse).
    Devuelve dict de listas: destaca, ambiente, ocasiones, alertas; cada item (texto, k)."""
    t = cafe.get("tags") or {}
    grupos = {
        "destaca": [h.get("producto") for h in t.get("productos_hero") or []] + list(t.get("productos_destacados") or [])
                   + list(t.get("señas_distintivas") or []),
        "ambiente": list(t.get("ambiente_tags") or []),
        "ocasiones": list(t.get("ideal_para") or []),
        "alertas": [a.get("alerta") if isinstance(a, dict) else a for a in t.get("alertas_recurrentes") or []],
    }
    out = {}
    for g, items in grupos.items():
        vistos, lista = set(), []
        for it in items:
            if not it or norm(it) in GENERICOS or norm(it) in vistos:
                continue
            vistos.add(norm(it))
            k = contar_item(cafe, re.sub(r"\(\d+ menci\w+\)", "", it))
            if k >= 2:
                lista.append((it, k))
        out[g] = sorted(lista, key=lambda x: -x[1])[:6]
    return out


def haversine_m(a, b):
    lat1, lon1, lat2, lon2 = map(radians, (a["latitud"], a["longitud"], b["latitud"], b["longitud"]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * asin(sqrt(h))


def cercanos(cafe, cafes, k=5):
    if cafe.get("latitud") is None:
        return []
    otros = [(haversine_m(cafe, c), c) for c in cafes.values()
             if c["id"] != cafe["id"] and c.get("latitud") is not None and not c["cerrado"]]
    return sorted(otros, key=lambda x: x[0])[:k]


# ---------------------------------------------------------------- ciudad (/cafes)
# Barrios como los guarda Firestore -> como se escriben (CABA tiene 48 barrios)
NOMBRE_BARRIO = {"Agronomia": "Agronomía", "Boca": "La Boca", "Constitucion": "Constitución",
                 "Nueva Pompeya": "Nueva Pompeya", "San Cristobal": "San Cristóbal", "San Nicolas": "San Nicolás",
                 "Velez Sarsfield": "Vélez Sarsfield", "Villa Gral. Mitre": "Villa General Mitre",
                 "Villa Ortuzar": "Villa Ortúzar", "Villa Pueyrredon": "Villa Pueyrredón"}


def nombre_barrio(b):
    return NOMBRE_BARRIO.get(b, b)


# Cómo se escribe cada marca (en Firestore varias están sin tildes)
NOMBRE_CADENA = {"cafe martinez": "Café Martínez", "tienda de cafe": "Tienda de Café",
                 "tostado cafe club": "Tostado Café Club", "kopi cafe": "Kopi Café", "le ble": "Le Blé",
                 "gorrion": "Gorrión", "molina panaderia cafe": "Molina Panadería Café"}


def marca_cadena(nombre):
    """'Café Martínez - Caballito (Av. ...)' -> 'cafe martinez'"""
    return norm(nombre).split(" - ")[0].split(" (")[0].strip()


def datos_ciudad(cfg, cafes, selecciones, cats_cfg):
    """Cifras agregadas de toda la ciudad. cfg: bloque `ciudad` de categorias_seo.yml."""
    abiertos = [c for c in cafes.values() if not c["cerrado"]]
    n = len(abiertos)
    min_b = cfg.get("min_cafes_barrio_proporcion", 30)
    por_barrio = Counter(c.get("barrio") for c in abiertos if c.get("barrio"))
    esp_barrio = Counter(c.get("barrio") for c in abiertos if c.get("barrio") and c.get("especialidad"))
    esp = sum(esp_barrio.values()) + sum(1 for c in abiertos if not c.get("barrio") and c.get("especialidad"))
    barrios = [{"nombre": b, "n": k, "esp": esp_barrio[b], "pct_esp": esp_barrio[b] / k}
               for b, k in sorted(por_barrio.items(), key=lambda kv: (-kv[1], kv[0]))]
    grandes = [b for b in barrios if b["n"] >= min_b]

    # cadenas: marca con al menos `min_locales_cadena` locales entre los marcados es_cadena
    cadena = [c for c in abiertos if c.get("es_cadena")]
    originales = {}
    for c in cadena:
        originales.setdefault(marca_cadena(c["nombre"]), Counter())[c["nombre"].split(" - ")[0].split(" (")[0].strip()] += 1
    marcas = Counter(marca_cadena(c["nombre"]) for c in cadena)
    top_cadenas = [{"nombre": NOMBRE_CADENA.get(m) or originales[m].most_common(1)[0][0], "n": k}
                   for m, k in marcas.most_common() if k >= cfg.get("min_locales_cadena", 5)]

    # atributos: cafés con >= min_resenas reseñas distintas que lo mencionan y menos alertas que evidencias
    atributos = []
    for a in cfg.get("atributos") or []:
        if a.get("categoria"):
            con = [x["cafe"] for x in selecciones.get(a["categoria"], []) if not x["cafe"]["cerrado"]]
        else:
            con = []
            for c in abiertos:
                ev, al = evidencia(c, a["directas"], a.get("alertas", ""))
                if len(ev) >= cfg.get("min_resenas", 2) and al < len(ev):
                    con.append(c)
        cuenta = Counter(c.get("barrio") for c in con)
        top = max(grandes, key=lambda b: (cuenta[b["nombre"]] / b["n"], b["n"]), default=None)
        atributos.append({"nombre": a["nombre"], "n": len(con), "pct": len(con) / n if n else 0,
                          "url": f"/cafes/{a['categoria']}" if a.get("categoria") and any(
                              c["slug"] == a["categoria"] for c in cats_cfg) else "",
                          "barrio_top": top["nombre"] if top and cuenta[top["nombre"]] >= 2 else "",
                          "pct_barrio_top": cuenta[top["nombre"]] / top["n"] if top else 0})
    atributos.sort(key=lambda x: -x["n"])

    n_res = [len(c["reseñas"]) for c in abiertos]
    return {"n": n, "esp": esp, "pct_esp": esp / n if n else 0, "barrios": barrios,
            "n_barrios": len(por_barrio),
            "top_esp": sorted(grandes, key=lambda b: (-b["pct_esp"], -b["n"]))[:5],
            "min_b": min_b, "n_cadena": len(cadena), "pct_cadena": len(cadena) / n if n else 0,
            "top_cadenas": top_cadenas, "atributos": atributos,
            "n_resenas": sum(n_res), "mediana_resenas": sorted(n_res)[len(n_res) // 2] if n_res else 0}
