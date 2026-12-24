# coding: utf-8
"""
Servido de las páginas SEO (/cafes/<slug>, /barrio/<slug>, /cafe/<slug>, /como-funciona).

El HTML se genera offline (seo/generar_paginas_seo.py) y se publica en Blob como un único
bundle JSON gzip. La app solo lo lee al arrancar (misma filosofía que el geojson) y lo sirve
desde memoria: sin render por request y sin callbacks de Dash.

Bundle (todas las claves opcionales salvo 'paginas'):
  {"version": 1, "generado": "...",
   "paginas": {"/cafe/boreal": "<html>", ...},
   "redirecciones": {"/cafe/viejo": "/cafe/nuevo"},      # mudanzas (campo redirige_a) -> 301
   "gone": ["/cafe/no-era-un-cafe"],                     # baja_motivo no_cafeteria -> 410
   "html_404": "<html>", "sitemap": "<xml>", "llms": "texto",
   "footer": [{"href": "/barrio/belgrano", "texto": "Cafés en Belgrano"}],
   "fichas": ["boreal", ...]}                            # slugs con ficha: link "Ver ficha" del mapa

El HTML del bundle trae el placeholder __AI_CONN__ (App Insights); se reemplaza acá con la
variable de entorno, para que el connection string no viaje en el Blob.
"""
import html as _html
import json
import os
import re
import time
from collections import Counter, deque

import requests
from flask import Response, g, jsonify, redirect, request

SEO_BUNDLE_URL = os.getenv('SEO_BUNDLE_URL',
                           'https://jsonbuscafe.blob.core.windows.net/contbuscafe/seo/sitio_latest.json')
SEO_BUNDLE_PATH = os.getenv('SEO_BUNDLE_PATH')   # desarrollo local: ruta a un bundle .json
DOMINIO = 'https://buscafes.com.ar'
CACHE_PAGINAS = 'public, max-age=3600'
CACHE_ERRORES = 'public, max-age=300'
PREFIJOS_SEO = ('/cafes/', '/barrio/', '/cafe/')

DIR_NOTAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'notas')

_BUNDLE = {'paginas': {}}
_NOTAS = []

# Bots que interesa auditar (ver sección 8 del brief). Google-Extended no tiene user agent propio:
# es solo un token de robots.txt.
BOTS = [
    ('Googlebot', re.compile(r'Googlebot|Google-InspectionTool', re.I)),
    ('Bingbot', re.compile(r'bingbot', re.I)),
    ('OAI-SearchBot', re.compile(r'OAI-SearchBot', re.I)),
    ('ChatGPT-User', re.compile(r'ChatGPT-User', re.I)),
    ('GPTBot', re.compile(r'GPTBot', re.I)),
    ('Claude-SearchBot', re.compile(r'Claude-SearchBot', re.I)),
    ('Claude-User', re.compile(r'Claude-User', re.I)),
    ('ClaudeBot', re.compile(r'ClaudeBot', re.I)),
    ('PerplexityBot', re.compile(r'PerplexityBot|Perplexity-User', re.I)),
    ('Applebot', re.compile(r'Applebot', re.I)),
    ('otro bot', re.compile(r'bot|crawler|spider|slurp', re.I)),
]
_HITS = deque(maxlen=5000)   # memoria del proceso: se pierde al reiniciar (el stdout queda en los logs de App Service)

# Mismos Disallow para todos: un bot con grupo propio ignora el grupo '*', así que se repiten.
ROBOTS_DISALLOW = ['/admin', '/api/', '/buscar', '/perfil']
ROBOTS_BOTS = ['Googlebot', 'Bingbot', 'OAI-SearchBot', 'ChatGPT-User', 'GPTBot', 'Claude-SearchBot',
               'Claude-User', 'ClaudeBot', 'PerplexityBot', 'Google-Extended']


def robots_txt():
    bloques = []
    for ua in ['*'] + ROBOTS_BOTS:
        bloques.append('\n'.join([f'User-agent: {ua}', 'Allow: /'] + [f'Disallow: {d}' for d in ROBOTS_DISALLOW]))
    return '\n\n'.join(bloques) + f'\n\nSitemap: {DOMINIO}/sitemap.xml\n'


def cargar_notas():
    """Notas (/notas): vienen en el repo, generadas con seo/generar_notas.py. No dependen del Blob."""
    global _NOTAS
    try:
        conn = os.getenv('APPLICATIONINSIGHTS_CONNECTION_STRING', '')
        with open(os.path.join(DIR_NOTAS, 'notas.json'), encoding='utf-8') as f:
            notas = json.load(f)
        for n in notas:
            with open(os.path.join(DIR_NOTAS, n['archivo']), encoding='utf-8') as f:
                n['html'] = f.read().replace('__AI_CONN__', conn)
        _NOTAS = notas
    except Exception as e:
        print(f'Notas: no se pudieron cargar ({e})')
    _BUNDLE.setdefault('paginas', {}).update({n['ruta']: n['html'] for n in _NOTAS})


def cargar_bundle():
    """Lee el bundle (archivo local o Blob). Si falla, la app arranca igual sin páginas SEO."""
    global _BUNDLE
    t0 = time.time()
    try:
        if SEO_BUNDLE_PATH:
            with open(SEO_BUNDLE_PATH, encoding='utf-8') as f:
                b = json.load(f)
        else:
            r = requests.get(SEO_BUNDLE_URL, timeout=20)   # el blob se sube con Content-Encoding gzip
            r.raise_for_status()
            b = r.json()
        conn = os.getenv('APPLICATIONINSIGHTS_CONNECTION_STRING', '')
        b['paginas'] = {k: v.replace('__AI_CONN__', conn) for k, v in (b.get('paginas') or {}).items()}
        if b.get('html_404'):
            b['html_404'] = b['html_404'].replace('__AI_CONN__', conn)
        _BUNDLE = b
        print(f"SEO: {len(b['paginas'])} páginas cargadas (bundle {b.get('generado', '?')}, "
              f"{time.time() - t0:.1f}s)")
        return True
    except Exception as e:
        print(f'SEO: no se pudo cargar el bundle ({e}); las rutas SEO responden 404')
        return False
    finally:
        cargar_notas()


def fichas():
    return set(_BUNDLE.get('fichas') or [])


def inyectar_en_index(index_string):
    """Footer estático con links a barrios/categorías y lista de fichas para el popup del mapa.
    Va en el HTML inicial de la SPA: un crawler lo ve sin ejecutar callbacks."""
    links = _BUNDLE.get('footer') or []
    items = ''.join(f'<li><a href="{_html.escape(l["href"])}">{_html.escape(l["texto"])}</a></li>' for l in links)
    nav = (f'<nav class="seo-guias" aria-label="Guías de cafés"><ul>{items}'
           f'<li><a href="/notas">Notas</a></li>'
           f'<li><a href="/como-funciona">Cómo funciona buscafes</a></li></ul></nav>')
    return (index_string
            .replace('__SEO_FOOTER__', nav)
            .replace('__SEO_FICHAS__', json.dumps(sorted(fichas())))
            .replace('__NOTAS_CAFE__', json.dumps({n['cafe_id']: n['ruta'] for n in _NOTAS if n.get('cafe_id')})))


def _bot(ua):
    for nombre, patron in BOTS:
        if patron.search(ua or ''):
            return nombre
    return None


def _html_404():
    if _BUNDLE.get('html_404'):
        return _BUNDLE['html_404']
    links = ''.join(f'<li><a href="{_html.escape(l["href"])}">{_html.escape(l["texto"])}</a></li>'
                    for l in _BUNDLE.get('footer') or [])
    return ('<!DOCTYPE html><html lang="es-AR"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="robots" content="noindex"><title>Página no encontrada - Buscafes</title></head>'
            '<body style="font-family:Montserrat,Arial,sans-serif;max-width:720px;margin:40px auto;padding:0 16px">'
            '<h1>No encontramos esta página</h1><p><a href="/">Ir al mapa de cafés</a></p>'
            f'<ul>{links}<li><a href="/como-funciona">Cómo funciona buscafes</a></li></ul></body></html>')


def _respuesta(cuerpo, status=200, mimetype='text/html', cache=CACHE_PAGINAS):
    r = Response(cuerpo, status=status, mimetype=mimetype)
    r.headers['Cache-Control'] = cache
    if mimetype == 'text/html':
        r.headers['Content-Type'] = 'text/html; charset=utf-8'
    g.seo_hit = True
    return r


def servir(ruta):
    p = _BUNDLE['paginas']
    if ruta in p:
        return _respuesta(p[ruta])
    if ruta in (_BUNDLE.get('redirecciones') or {}):
        g.seo_hit = True
        r = redirect(_BUNDLE['redirecciones'][ruta], code=301)
        r.headers['Cache-Control'] = CACHE_PAGINAS
        return r
    if ruta in set(_BUNDLE.get('gone') or []):
        return _respuesta(_html_404(), status=410, cache=CACHE_ERRORES)
    if ruta.endswith('/') and ruta.rstrip('/') in p:   # /cafe/boreal/ -> /cafe/boreal
        g.seo_hit = True
        return redirect(ruta.rstrip('/'), code=301)
    return _respuesta(_html_404(), status=404, cache=CACHE_ERRORES)


def registrar(server, verificar_admin, al_recargar=None):
    """Rutas Flask sobre app.server. Se registran antes de que Dash atienda su catch-all."""

    @server.route('/cafes', strict_slashes=False)   # página resumen; /cafes/ -> 301 a /cafes en servir()
    @server.route('/cafes/<slug>')
    @server.route('/barrio/<slug>')
    @server.route('/cafe/<slug>')
    @server.route('/como-funciona')
    @server.route('/notas', strict_slashes=False)
    @server.route('/notas/<slug>')
    def seo_pagina(slug=None):
        return servir(request.path)

    @server.route('/robots.txt')
    def seo_robots():
        return _respuesta(robots_txt(), mimetype='text/plain')

    @server.route('/sitemap.xml')
    def seo_sitemap():
        if not _BUNDLE.get('sitemap'):
            return _respuesta('', status=404, mimetype='application/xml', cache=CACHE_ERRORES)
        extra = ''.join(f"  <url><loc>{DOMINIO}{n['ruta']}</loc><lastmod>{n['fecha']}</lastmod></url>\n" for n in _NOTAS)
        return _respuesta(_BUNDLE['sitemap'].replace('</urlset>', extra + '</urlset>'), mimetype='application/xml')

    @server.route('/llms.txt')
    def seo_llms():
        if not _BUNDLE.get('llms'):
            return _respuesta('', status=404, mimetype='text/plain', cache=CACHE_ERRORES)
        return _respuesta(_BUNDLE['llms'], mimetype='text/plain')

    @server.before_request
    def seo_404_real():
        """Dash responde 200 con la SPA para cualquier ruta (catch-all '/<path:path>'), así que
        un link roto sería un 'soft 404'. La SPA no usa rutas propias (todo pasa por '/'),
        entonces lo que caiga en el catch-all devuelve 404 de verdad."""
        g.seo_t0 = time.time()
        regla = request.url_rule.rule if request.url_rule else None
        if request.method == 'GET' and (regla is None or regla.endswith('<path:path>')):
            return servir(request.path)

    @server.after_request
    def seo_log(resp):
        if getattr(g, 'seo_hit', False):
            ua = request.headers.get('User-Agent', '')
            hit = {'t': time.strftime('%Y-%m-%dT%H:%M:%S'), 'ruta': request.path, 'status': resp.status_code,
                   'ms': round((time.time() - g.get('seo_t0', time.time())) * 1000, 1),
                   'bot': _bot(ua), 'ua': ua[:200]}
            _HITS.append(hit)
            print('SEO_HIT ' + json.dumps(hit, ensure_ascii=False), flush=True)   # stdout de gunicorn va a un pipe
        return resp

    @server.route('/admin/recargar-seo', methods=['POST'])
    def admin_recargar_seo():
        # Recarga el bundle en la memoria de ESTE proceso. Asume un solo worker de gunicorn
        # (--workers 1 en startup.txt): con más workers, cada uno tendría su propia copia y
        # solo se recargaría el que atienda este request.
        body = request.get_json(silent=True) or {}
        if not verificar_admin(body.get('token', '')):
            return jsonify({'error': 'No autorizado'}), 403
        ok = cargar_bundle()
        if ok and al_recargar:
            al_recargar()
        return jsonify({'ok': ok, 'paginas': len(_BUNDLE['paginas']), 'generado': _BUNDLE.get('generado')}), \
            (200 if ok else 500)

    @server.route('/admin/seo-stats', methods=['POST'])
    def admin_seo_stats():
        body = request.get_json(silent=True) or {}
        if not verificar_admin(body.get('token', '')):
            return jsonify({'error': 'No autorizado'}), 403
        hits = list(_HITS)
        return jsonify({'desde_reinicio': len(hits),
                        'por_bot': Counter(h['bot'] or 'humano/otro' for h in hits),
                        'por_ruta': Counter(h['ruta'] for h in hits).most_common(50),
                        'ultimos': hits[-50:]})
