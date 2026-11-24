"""'Lo destacado' del popup del mapa: hasta 1 producto + 1 seña distintiva por café.

Sale de los tags ya auditados (productos_hero / productos_destacados / señas_distintivas).
Lo genérico ("café", "atención amable", "precios accesibles"...) se descarta: en un mapa
de cafeterías no distingue a nadie. Si no queda nada, el café no muestra la línea.
"""
import math
import re
import unicodedata
from collections import Counter


def _n(s):
    s = unicodedata.normalize('NFD', (s or '').lower().strip())
    return ''.join(c for c in s if unicodedata.category(c) != 'Mn')


def _raiz(s):
    """medialuna/medialunas, tostado/tostados cuentan como lo mismo."""
    return ' '.join(w[:-1] if len(w) > 4 and w.endswith('s') else w for w in _n(s).split())


PROD_GENERICOS = {
    'cafe', 'el cafe', 'cafes', 'cafecito', 'coffee', 'cafe de especialidad', 'cafe de calidad',
    'cafe rico', 'el cafe de especialidad', 'comida', 'comidas', 'pasteleria', 'desayuno', 'desayunos',
    'brunch', 'merienda', 'meriendas', 'almuerzo', 'cafe con leche', 'bebidas', 'dulces',
    'tortas', 'torta', 'productos', 'platos', 'menu', 'opciones',
}
PROD_GENERICO_RE = re.compile(r'variad|^pasteleria|^reposteria|^opciones|^productos')

SENA_GENERICA_INICIO = re.compile(
    r'^(atencion|trato|servicio|buena atencion|excelente atencion|muy buena atencion|personal|'
    r'precio|precios|buenos precios|buena relacion|relacion precio|ubicacion|ubicado|ubicada|'
    r'porciones|cafe de especialidad|cafe de calidad|buen cafe|variedad|amplia variedad|gran variedad|'
    r'calidad|productos|limpieza|lugar limpio|rapidez|ambiente|clientes|cuidado|'
    r'carta|menu|opciones para llevar|venta para llevar|para llevar|pedido|pedis|se pide|'
    r'pago|aceptan|pasteleria (destacada|variada|casera)|comida casera|buena comida)')
SENA_GENERICA_EN = re.compile(r'descuento|efectivo|precios? accesibles?|tarjeta|\d+ ?%|para llevar|'
                              r'franquicia|sucursal|cadena|^opciones (dulces|saladas)|^variedad')
MAX_SENA = 48   # más largo no entra prolijo en el popup


def _productos(tags):
    out = []
    for h in tags.get('productos_hero') or []:
        if isinstance(h, dict) and isinstance(h.get('producto'), str):
            out.append((h['producto'], h.get('menciones') or 0, True))
    for p in tags.get('productos_destacados') or []:
        txt = p if isinstance(p, str) else (p.get('producto') or p.get('tag') if isinstance(p, dict) else None)
        if isinstance(txt, str) and txt.strip():
            out.append((txt, 0, False))
    return [x for x in out
            if _n(x[0]) not in PROD_GENERICOS and not PROD_GENERICO_RE.search(_n(x[0]))]


def frecuencias_productos(lista_tags):
    """En cuántos cafés aparece cada producto (para premiar lo raro)."""
    df = Counter()
    for tags in lista_tags:
        df.update({_raiz(t) for t, _, _ in _productos(tags or {})})
    return df, max(1, len(lista_tags))


def _producto(tags, df, n_total):
    ps = _productos(tags)
    idf = lambda t: math.log(n_total / max(1, df[_raiz(t)]))
    heroes = [p for p in ps if p[2]]
    if heroes:   # las menciones mandan; la rareza solo inclina la balanza
        return max(heroes, key=lambda p: p[1] * (1 + 0.3 * idf(p[0])))[0]
    if ps:
        return max(ps, key=lambda p: idf(p[0]))[0]
    return None


def _sena(tags, producto):
    for s in tags.get('señas_distintivas') or []:
        if not isinstance(s, str) or not s.strip() or len(s) > MAX_SENA:
            continue
        ns = _n(s)
        if SENA_GENERICA_INICIO.match(ns) or SENA_GENERICA_EN.search(ns):
            continue
        if producto and _raiz(producto) in _raiz(s):   # no repetir el producto
            continue
        return s.strip()
    return None


def destacados(tags, df, n_total):
    """Lista de 0 a 2 textos: [producto, seña] (cualquiera puede faltar)."""
    tags = tags or {}
    p = _producto(tags, df, n_total)
    s = _sena(tags, p)
    return [x.strip() for x in (p, s) if x]
