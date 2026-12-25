"""Campanita de novedades del header (mapa, /perfil y /comunidad).

Las novedades se escriben a mano en novedades.json (se publican con el deploy):
  id          fijo y único: es lo que el navegador recuerda como ya visto. No cambiarlo.
  fecha       "AAAA-MM-DD"
  tipo        etiqueta corta: Nota, Mapa, Buscador, Comunidad...
  titulo, texto
  link, link_texto, imagen   opcionales (imagen chica y cuadrada, ~160 px)

Son avisos dentro de la app, no notificaciones push. El punto rojo aparece si hay alguna
novedad de los últimos DIAS_AVISO días sin ver; lo visto se guarda en localStorage.
"""
import html as _h
import json
import os
from datetime import date

ARCHIVO = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'novedades.json')
MAX_VISIBLES = 8
DIAS_AVISO = 30

_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre"]


def leer():
    """Más nuevas primero. Si el archivo está mal, la app arranca igual con la lista vacía."""
    try:
        with open(ARCHIVO, encoding='utf-8') as f:
            items = [{**n, '_fecha': date.fromisoformat(n['fecha'])} for n in json.load(f)]
        if any(not n.get('id') or not n.get('titulo') for n in items):
            raise ValueError('hay una novedad sin id o sin titulo')
    except Exception as e:
        print(f'Novedades: no se pudieron cargar ({e})')
        return []
    items.sort(key=lambda n: n['_fecha'], reverse=True)
    return items[:MAX_VISIBLES]


def _item(n):
    def esc(k):
        return _h.escape(str(n.get(k) or ''), quote=True)
    f = n['_fecha']
    imagen = f'<img src="{esc("imagen")}" alt="" loading="lazy" width="64" height="64">' if n.get('imagen') else ''
    texto = f'<span class="nov-texto">{esc("texto")}</span>' if n.get('texto') else ''
    cta = f'<span class="nov-cta">{esc("link_texto") or "Ver más"} →</span>' if n.get('link') else ''
    cuerpo = (f'<span class="nov-cuerpo"><span class="nov-meta">{esc("tipo")} · '
              f'<time datetime="{f}">{f.day} de {_MESES[f.month - 1]}</time></span>'
              f'<span class="nov-titulo">{esc("titulo")}</span>{texto}{cta}</span>{imagen}')
    if n.get('link'):
        cuerpo = f'<a class="nov-fila" href="{esc("link")}">{cuerpo}</a>'
    else:
        cuerpo = f'<div class="nov-fila">{cuerpo}</div>'
    return f'<li data-id="{esc("id")}" data-fecha="{f}">{cuerpo}</li>'


BOTON = """<button type="button" id="nov-btn" class="nov-btn" aria-label="Novedades" title="Novedades" aria-expanded="false" aria-controls="nov-panel">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg>
        <span id="nov-punto" class="nov-punto" hidden></span>
      </button>"""

_PANEL = """
  <style>
    .nov-btn { position: relative; display: flex; align-items: center; justify-content: center; width: 32px; height: 32px; padding: 0; border: 0; border-radius: 50%; background: rgba(218,198,154,.2); color: #fff; cursor: pointer; transition: background .2s, color .2s; -webkit-tap-highlight-color: transparent; }
    .nov-btn::after { content: ""; position: absolute; inset: -6px -4px; }
    .nov-btn:hover, .nov-btn[aria-expanded="true"] { background: #dac69a; color: #104547; }
    .nov-btn:focus-visible, .nov-panel a:focus-visible { outline: 2px solid #dac69a; outline-offset: 2px; }
    .nov-btn svg { width: 18px; height: 18px; }
    .nov-punto { position: absolute; top: 0; right: 0; width: 9px; height: 9px; border-radius: 50%; background: #e2583e; border: 2px solid #104547; }
    .nov-panel { position: fixed; top: 63px; right: 16px; z-index: 2650; width: 360px; max-width: calc(100vw - 24px); max-height: min(560px, calc(100vh - 150px)); overflow-y: auto; overscroll-behavior: contain; box-sizing: border-box; background: #fff; color: #222; border-radius: 12px; box-shadow: 0 8px 32px rgba(0,0,0,.28); font-family: 'Montserrat', Arial, sans-serif; text-align: left; }
    .nov-panel[hidden], .nov-punto[hidden] { display: none; }
    .nov-panel h2 { position: sticky; top: 0; z-index: 1; margin: 0; padding: 14px 16px 10px; background: #fff; border-bottom: 1px solid #eee; color: #104547; font-size: 16px; font-weight: 700; line-height: 1.3; }
    .nov-panel ul { list-style: none; margin: 0; padding: 0; }
    .nov-panel li + li { border-top: 1px solid #eee; }
    .nov-panel li.nov-nueva { background: #faf6ea; }
    .nov-fila { display: flex; gap: 12px; align-items: flex-start; padding: 12px 16px; color: inherit; text-decoration: none; }
    a.nov-fila:hover .nov-cta { text-decoration: underline; }
    .nov-cuerpo { flex: 1; min-width: 0; }
    .nov-cuerpo > span { display: block; }
    .nov-meta { font-size: 11px; color: #5f6b6b; }
    .nov-titulo { margin-top: 2px; font-size: 14px; font-weight: 700; line-height: 1.35; color: #104547; }
    .nov-texto { margin-top: 3px; font-size: 13px; line-height: 1.45; color: #444; }
    .nov-cta { margin-top: 5px; font-size: 12px; font-weight: 700; color: #104547; }
    .nov-fila img { flex: none; width: 64px; height: 64px; border-radius: 8px; object-fit: cover; }
    @media (max-width: 768px) { .nov-btn { width: 28px; height: 28px; } .nov-btn svg { width: 16px; height: 16px; } .nov-panel { right: 12px; top: 60px; } }
  </style>
  <div id="nov-panel" class="nov-panel" role="region" aria-labelledby="nov-h" hidden>
    <h2 id="nov-h">Novedades</h2>
    <ul>__ITEMS__</ul>
  </div>
  <script>
  (function() {
    var CLAVE = 'bc_novedades_vistas';
    var btn = document.getElementById('nov-btn');
    var panel = document.getElementById('nov-panel');
    var punto = document.getElementById('nov-punto');
    var items = [].slice.call(panel.querySelectorAll('li'));
    var vistas = [];
    try { vistas = JSON.parse(localStorage.getItem(CLAVE)) || []; } catch (e) {}
    if (!Array.isArray(vistas)) vistas = [];

    var limite = Date.now() - __DIAS__ * 864e5;
    var nuevas = items.filter(function(li) {
      return vistas.indexOf(li.dataset.id) === -1 && new Date(li.dataset.fecha).getTime() >= limite;
    });
    nuevas.forEach(function(li) { li.classList.add('nov-nueva'); });
    punto.hidden = !nuevas.length;
    if (nuevas.length) btn.setAttribute('aria-label', 'Novedades, ' + nuevas.length + ' sin ver');

    function track(nombre, props) { if (window.bcTrack) window.bcTrack(nombre, props); }

    function abrir() {
      panel.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
      track('novedades_abiertas', { sin_ver: nuevas.length });
      punto.hidden = true;
      btn.setAttribute('aria-label', 'Novedades');
      try { localStorage.setItem(CLAVE, JSON.stringify(items.map(function(li) { return li.dataset.id; }))); } catch (e) {}
    }
    function cerrar() {
      if (panel.hidden) return;
      panel.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
      nuevas.forEach(function(li) { li.classList.remove('nov-nueva'); });
      nuevas = [];
    }

    btn.addEventListener('click', function() { panel.hidden ? abrir() : cerrar(); });
    // En captura: Leaflet frena los eventos del mapa antes de que lleguen a document
    document.addEventListener('pointerdown', function(e) {
      if (!panel.contains(e.target) && !btn.contains(e.target)) cerrar();
    }, true);
    document.addEventListener('keydown', function(e) {
      if (e.key === 'Escape' && !panel.hidden) { cerrar(); btn.focus(); }
    });
    panel.addEventListener('click', function(e) {
      var a = e.target.closest('a');
      if (a) track('novedad_click', { novedad: a.closest('li').dataset.id });
    });
  })();
  </script>
"""


def insertar(html):
    """Reemplaza los marcadores __NOVEDADES_BTN__ y __NOVEDADES_PANEL__ de una página."""
    items = leer()
    if not items:   # sin novedades no se muestra la campanita
        return html.replace('__NOVEDADES_BTN__', '').replace('__NOVEDADES_PANEL__', '')
    panel = _PANEL.replace('__DIAS__', str(DIAS_AVISO)).replace('__ITEMS__', ''.join(map(_item, items)))
    return html.replace('__NOVEDADES_BTN__', BOTON).replace('__NOVEDADES_PANEL__', panel)
