# -*- coding: utf-8 -*-
"""
Notas largas de buscafes (/notas). Offline: lee el .md y las fotos de marketing/notas/ (no versionados)
y deja listo lo que sirve la app:

  python seo/generar_notas.py   -> notas/<slug>.html, notas/index.html, notas/notas.json
                                   y assets/notas/<slug>/*.webp|mp4

Se publica con el deploy (push a main). notas.json también le dice al mapa qué café tiene nota
(marker destacado y link en el popup). Para sumar una nota: agregarla a NOTAS.
"""
import json
import shutil
import sys
from datetime import date
from pathlib import Path

from PIL import Image

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
sys.path.insert(0, str(AQUI))
sys.path.insert(0, str(RAIZ / "marketing" / "notas" / "la-esquinita"))
import armar_vista_previa as V            # mismo parser que la vista previa: se publica lo que se ve ahí
from generar_paginas_seo import DOMINIO, env, jsonld_migas, migas

NOTAS = [{
    "slug": "la-esquinita-saavedra",
    "serie": "Esencia barrial · Saavedra",
    "cafe_id": "ChIJIyGCVAC3vJURbNj1NRWiClg",
    "cafe": "La Esquinita",
    "fecha": "2026-12-24",
    "titulo_seo": "La Esquinita, café de especialidad en Saavedra | Buscafes",
    "descripcion": "Cómo María Victoria logró que los vecinos de Saavedra probaran café de especialidad en "
                   "La Esquinita, una cafetería de barrio en Jaramillo 4000.",
    "encuadre": {"190317": "50% 100%"},   # qué parte se ve al recortar (por defecto, el centro)
}]
FOOTER = []   # solo la columna fija de base.html


def esc(t):
    return V.html.escape(t, quote=True)


def medio(nota, fid, destino, unica, portada):
    """Copia una foto (webp) o video a assets/ y devuelve (html, url, tamaño)."""
    base = f"/assets/notas/{nota['slug']}/"
    alt = esc(V.DESCR.get(fid, nota["cafe"]).replace("VIDEO · ", "").replace("DE ELLOS · ", "") + f" - {nota['cafe']}")
    if fid.startswith("v"):
        origen = Path(V.WEB) / f"{fid[1:]}.mp4"
        shutil.copyfile(origen, destino / f"{fid}.mp4")
        return f'<video src="{base}{fid}.mp4" muted loop playsinline preload="metadata" aria-label="{alt}"></video>', None
    im = Image.open(Path(V.WEB) / f"{fid}.jpg").convert("RGB")
    im.save(destino / f"{fid}.webp", quality=80, method=6)
    cls = ' class="vertical"' if unica and im.height > im.width else ""
    pos = nota["encuadre"].get(fid)
    estilo = f' style="object-position:{pos}"' if pos else ""
    carga = 'fetchpriority="high"' if portada else 'loading="lazy"'
    return (f'<img src="{base}{fid}.webp" width="{im.width}" height="{im.height}" alt="{alt}" {carga}{cls}{estilo}>',
            f"{base}{fid}.webp")


def figura(nota, ids, epi, destino, portada=False):
    if not ids:
        return ""
    fila = "".join(medio(nota, i, destino, len(ids) == 1, portada)[0] for i in ids)
    pie = f"<figcaption>{V.inline(epi)}</figcaption>" if epi else ""
    return (f'<figure class="foto{" portada" if portada else ""}"><div class="fila{" dos" if len(ids) > 1 else ""}">'
            f"{fila}</div>{pie}</figure>")


def generar(nota):
    destino = RAIZ / "assets" / "notas" / nota["slug"]
    shutil.rmtree(destino, ignore_errors=True)   # solo contiene lo que genera este script
    destino.mkdir(parents=True)
    txt = V.leer_md()
    titulo, parrafos = V.leer_nota(txt)
    slots, epi = V.leer_fotos(txt, parrafos)
    portada = slots["__hero"]
    partes = [figura(nota, portada, epi.get("__hero"), destino, portada=True)]
    for i, p in enumerate(parrafos):
        cls = ' class="lead"' if i == 0 else (' class="pie"' if p.startswith("📍") else "")
        p = p.replace("[Ver en el mapa →]", f"[Ver en el mapa →]({DOMINIO}/?cafe={nota['cafe_id']})")
        partes.append(f"<p{cls}>{V.inline(p)}</p>")
        partes.append(figura(nota, slots[V.ancla(p)], epi.get(V.ancla(p)), destino))
    # WhatsApp e Instagram muestran mejor un JPG apaisado que un webp vertical
    im = Image.open(Path(V.WEB) / f"{portada[0]}.jpg").convert("RGB")
    alto = int(im.width * 630 / 1200)
    y = int((im.height - alto) * .55)
    im.crop((0, y, im.width, y + alto)).resize((1200, 630)).save(destino / "og.jpg", quality=85)
    ruta = f"/notas/{nota['slug']}"
    base = f"/assets/notas/{nota['slug']}/"
    m = migas(("Notas", "/notas"), (nota["cafe"], ruta))
    html = env.get_template("nota.html").render(
        titulo=nota["titulo_seo"], descripcion=nota["descripcion"], dominio=DOMINIO, ruta=ruta, indexable=True,
        migas=m, fecha=None, fecha_texto=None, footer_grupos=FOOTER, imagen_og=base + "og.jpg",
        jsonld=[jsonld_migas(m), {
            "@context": "https://schema.org", "@type": "Article", "headline": titulo, "inLanguage": "es-AR",
            "description": nota["descripcion"], "image": DOMINIO + base + "og.jpg", "url": DOMINIO + ruta,
            "datePublished": nota["fecha"], "dateModified": date.today().isoformat(),
            "author": {"@type": "Organization", "name": "Buscafes", "url": DOMINIO},
            "publisher": {"@type": "Organization", "name": "Buscafes", "url": DOMINIO},
            "about": {"@type": "CafeOrCoffeeShop", "name": nota["cafe"], "address": "Jaramillo 4000, Saavedra, Buenos Aires"}}],
        serie=nota["serie"], h1=titulo, cuerpo_html="\n".join(x for x in partes if x))
    (RAIZ / "notas" / f"{nota['slug']}.html").write_text(html, encoding="utf-8", newline="\n")
    return {"ruta": ruta, "archivo": f"{nota['slug']}.html", "titulo": titulo, "serie": nota["serie"],
            "cafe_id": nota["cafe_id"], "fecha": date.today().isoformat(), "imagen": base + f"{portada[0]}.webp"}


def main():
    (RAIZ / "notas").mkdir(exist_ok=True)
    lista = [generar(n) for n in NOTAS]
    m = migas(("Notas", "/notas"))
    html = env.get_template("notas.html").render(
        titulo="Notas: historias de cafés de barrio en Buenos Aires | Buscafes",
        descripcion="Historias de cafés de barrio de Buenos Aires, contadas desde adentro.",
        dominio=DOMINIO, ruta="/notas", indexable=True, migas=m, jsonld=[jsonld_migas(m)], fecha=None,
        fecha_texto=None, footer_grupos=FOOTER, h1="Notas",
        intro="Historias de cafés de barrio, contadas desde adentro.", notas=lista)
    (RAIZ / "notas" / "index.html").write_text(html, encoding="utf-8", newline="\n")
    lista.insert(0, {"ruta": "/notas", "archivo": "index.html", "fecha": date.today().isoformat()})
    (RAIZ / "notas" / "notas.json").write_text(json.dumps(lista, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print("OK:", ", ".join(n["ruta"] for n in lista))


if __name__ == "__main__":
    main()
