"""Stories de Instagram (1080x1920) de uno o más eventos.

  python eventos/story/generar.py <carpeta_salida> eventos/publicar/x.json [...]

Por cada evento publicado genera <id>_manana.png (para subir el día anterior) y <id>_hoy.png.
Si faltan 2 días o más, también <id>_proximos.png ("Próximos eventos"), para subir antes.
La tarjeta sale de eventos.tarjeta() con los estilos de buscafes.com.ar/comunidad, así que no
depende de que el evento ya se vea en el sitio.
"""
import json
import sys
from datetime import timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parents[1]))
import eventos as ev  # noqa: E402

# clave, renglón blanco, renglón beige, días antes del evento con que se arma la tarjeta
PROXIMOS = ("proximos", "Próximos", "eventos", 30)  # 30: sin "Hoy" ni "Mañana", sirve cualquier día previo
VERSIONES = (("manana", "El evento", "de mañana", 1), ("hoy", "El evento", "del día", 0))


def main():
    salida = Path(sys.argv[1]).resolve()
    salida.mkdir(parents=True, exist_ok=True)
    lista = []
    for archivo in sys.argv[2:]:
        datos = json.loads(Path(archivo).read_text(encoding="utf-8"))
        lista += datos if isinstance(datos, list) else [datos]

    plantilla = (AQUI / "plantilla.html").read_text(encoding="utf-8")
    with sync_playwright() as p:
        b = p.chromium.launch()
        web = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=3)
        web.goto("https://buscafes.com.ar/comunidad")
        web.wait_for_timeout(3000)
        # La barra de abajo del sitio es fija y tapaba los botones de la tarjeta.
        web.evaluate("""() => document.querySelectorAll('body *').forEach(n => {
            if (getComputedStyle(n).position === 'fixed') n.style.setProperty('display', 'none', 'important');
        })""")
        for e in lista:
            if not e.get("publicado", True):
                continue
            ini = ev._fecha(e["fecha_inicio"])
            e = {**e, "_ini": ini, "_fin": ev._fecha(e.get("fecha_fin")) or ini}
            geo = {str(e.get("cafe_id") or ""): {"barrio": e.get("barrio", "")}} if e.get("cafe_id") else {}
            versiones = ((PROXIMOS,) if (ini - ev.hoy_ar()).days >= 2 else ()) + VERSIONES
            for clave, titulo1, titulo2, dias in versiones:
                web.evaluate(
                    "h => { document.querySelector('#sec-eventos .seccion-preview').innerHTML = h; }",
                    ev.tarjeta(e, geo, ini - timedelta(days=dias)))
                # Si la fecha se pasa por poco, se achica para que "hs" no quede solo en otra línea.
                web.evaluate("""() => {
                    const c = document.querySelector('#sec-eventos .evento-cuando');
                    const base = parseFloat(getComputedStyle(c).fontSize);
                    c.style.whiteSpace = 'nowrap';
                    for (let t = base; t >= base * 0.88; t -= 0.25) {
                        c.style.fontSize = t + 'px';
                        if (c.scrollWidth <= c.clientWidth) return;
                    }
                    c.style.whiteSpace = c.style.fontSize = '';
                }""")
                web.wait_for_timeout(300)
                card = AQUI / "_card.png"
                pagina = AQUI / "_story.html"
                web.locator("#sec-eventos").screenshot(path=card)
                pagina.write_text(plantilla.replace("__TITULO1__", titulo1).replace("__TITULO2__", titulo2)
                                  .replace("__CARD__", card.name), encoding="utf-8")
                q = b.new_page(viewport={"width": 1080, "height": 1920})
                q.goto(pagina.as_uri())
                q.evaluate("document.fonts.ready.then(() => true)")
                q.wait_for_timeout(800)
                destino = salida / f"{e['id']}_{clave}.png"
                q.locator("#story").screenshot(path=destino)
                q.close()
                card.unlink()
                pagina.unlink()
                print("story:", destino.name)
        b.close()


if __name__ == "__main__":
    main()
