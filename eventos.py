"""Eventos de cafeterías para la sección Comunidad.

Fuente: colección `eventos` de Firestore (se lee con el Admin SDK del servidor, así que no
hace falta abrir reglas para el navegador). Se cachea unos minutos: cargar un evento no
requiere deploy ni reinicio.

Campos de cada documento (id = slug legible, p. ej. "duoh-2-anios-2026-12-12"):
  cafe_id        place_id del café en el mapa (opcional; si está, el evento linkea al café)
  cafe_nombre    nombre a mostrar
  titulo         título corto del evento
  descripcion    1-3 líneas
  fecha_inicio   "AAAA-MM-DD"
  fecha_fin      "AAAA-MM-DD" (opcional; si falta = fecha_inicio). Se oculta al día siguiente.
  horario        texto libre, p. ej. "9 a 14 y 16 a 21 hs"
  direccion      opcional (si falta se usa la del mapa)
  link           post de Instagram o web del evento
  fuente         "instagram", "cafeteria", ... (interno)
  publicado      bool; solo se muestran los True
"""
import html as _h
import time
from datetime import datetime, timedelta, timezone

_TZ_AR = timezone(timedelta(hours=-3))
_CACHE = {"t": 0.0, "eventos": None}
_TTL = 600  # segundos

_DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre"]


def hoy_ar():
    return datetime.now(_TZ_AR).date()


def _fecha(s):
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def vigentes(docs, hoy=None):
    """Filtra publicados que no terminaron y ordena por fecha de inicio."""
    hoy = hoy or hoy_ar()
    out = []
    for e in docs:
        ini = _fecha(e.get("fecha_inicio"))
        fin = _fecha(e.get("fecha_fin")) or ini
        if not e.get("publicado") or not ini or fin < hoy:
            continue
        out.append({**e, "_ini": ini, "_fin": fin})
    out.sort(key=lambda e: (e["_ini"], e.get("cafe_nombre", "")))
    return out


def leer_eventos(get_db):
    """Eventos vigentes, con caché. Si Firestore falla, devuelve lo último que tenía (o [])."""
    ahora = time.time()
    if _CACHE["eventos"] is not None and ahora - _CACHE["t"] < _TTL:
        return vigentes(_CACHE["eventos"])
    try:
        docs = [{**d.to_dict(), "id": d.id}
                for d in get_db().collection("eventos").where("publicado", "==", True).stream()]
        _CACHE.update(t=ahora, eventos=docs)
    except Exception as err:  # sin credenciales en local, red, etc.
        print("eventos: no se pudo leer Firestore:", err)
        _CACHE["t"] = ahora  # no reintentar en cada request
        if _CACHE["eventos"] is None:
            _CACHE["eventos"] = []
    return vigentes(_CACHE["eventos"])


def _cuando(e, hoy):
    ini, fin = e["_ini"], e["_fin"]
    if ini <= hoy <= fin:
        rel = "Hoy"
    elif ini == hoy + timedelta(days=1):
        rel = "Mañana"
    else:
        rel = None
    txt = f"{_DIAS[ini.weekday()]} {ini.day} de {_MESES[ini.month - 1]}"
    if fin != ini:
        txt += f" al {_DIAS[fin.weekday()]} {fin.day} de {_MESES[fin.month - 1]}"
    return rel, txt[0].upper() + txt[1:]


def tarjeta(e, geo_lookup, hoy=None):
    hoy = hoy or hoy_ar()
    esc = lambda s: _h.escape(str(s or ""), quote=True)
    geo = geo_lookup.get(str(e.get("cafe_id") or ""), {})
    nombre = e.get("cafe_nombre") or geo.get("nombre", "")
    direccion = e.get("direccion") or geo.get("dir", "")
    barrio = geo.get("barrio", "")
    rel, fecha_txt = _cuando(e, hoy)
    ini = e["_ini"]

    acciones = []
    if geo:
        acciones.append(f'<a class="evento-btn" href="/?cafe={esc(e["cafe_id"])}">Ver en el mapa</a>')
    if e.get("link"):
        acciones.append(f'<a class="evento-btn evento-btn-sec" href="{esc(e["link"])}" '
                        f'target="_blank" rel="noopener">Ver publicación ↗</a>')

    return f"""
        <div class="evento-card">
            <div class="evento-fecha">
                <div class="evento-fecha-dia">{ini.day}</div>
                <div class="evento-fecha-mes">{_MESES[ini.month - 1][:3]}</div>
            </div>
            <div class="evento-info">
                <div class="evento-cafe">☕ {esc(nombre)}{f' · {esc(barrio)}' if barrio else ''}</div>
                <div class="evento-titulo">{esc(e.get("titulo"))}</div>
                <div class="evento-cuando">{f'<span class="evento-rel">{rel}</span> ' if rel else ''}{esc(fecha_txt)}{f' · {esc(e["horario"])}' if e.get("horario") else ''}</div>
                {f'<div class="evento-desc">{esc(e.get("descripcion"))}</div>' if e.get("descripcion") else ''}
                {f'<div class="evento-dir">📍 {esc(direccion)}</div>' if direccion else ''}
                {f'<div class="evento-acciones">{"".join(acciones)}</div>' if acciones else ''}
            </div>
        </div>"""


CTA = """
        <div class="evento-cta">
            ¿Tenés una cafetería y organizás algo? Mandanos el evento por
            <a href="https://www.instagram.com/buscafes.ai" target="_blank" rel="noopener">Instagram</a>
            o <a href="mailto:buscafes.ai@gmail.com?subject=Evento%20para%20Buscafes">mail</a> y lo publicamos.
        </div>"""

VACIO = """
        <div class="empty-state">
            <div class="empty-icon">📅</div>
            <p>No hay eventos próximos por ahora.</p>
        </div>"""


def bloques_html(eventos, geo_lookup, n_preview=2):
    """(preview, cuerpo): los primeros n en el preview, el resto + CTA en el desplegable."""
    hoy = hoy_ar()
    cards = [tarjeta(e, geo_lookup, hoy) for e in eventos]
    preview = "".join(cards[:n_preview]) or VACIO
    cuerpo = "".join(cards[n_preview:]) + CTA
    return preview, cuerpo
