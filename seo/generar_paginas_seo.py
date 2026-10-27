# -*- coding: utf-8 -*-
"""
Pipeline offline de las páginas SEO: arma, renderiza y publica el bundle que sirve seo_servidor.py.

  python seo/generar_paginas_seo.py construir   -> local/seo/sitio/ (un .html por página, para revisar),
                                                   local/seo/sitio_latest.json (bundle) y
                                                   local/seo/paginas_seo.json (registro: hash, fecha, indexable)
  python seo/generar_paginas_seo.py publicar    -> sube el bundle a Blob (contbuscafe/seo/sitio_latest.json, gzip).
                                                   Después: POST /admin/recargar-seo (o reiniciar la app).
  python seo/generar_paginas_seo.py respaldar-resenas
                                                -> copia reseñas_consolidadas4.xlsx al contenedor PRIVADO 'respaldos'

Fecha honesta: cada página se renderiza sin fecha, se hashea, y si el hash es igual al del registro
se conserva la fecha anterior. La misma fecha va a la página, al JSON-LD (dateModified), al registro
y al lastmod del sitemap.

Las conexiones a Blob leen AZURE_STORAGE_CONNECTION_STRING del entorno o de C:\\Users\\Lucas\\.env.
"""
import gzip
import hashlib
import html
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
SALIDA = RAIZ / "local" / "seo"
DIR_SITIO = SALIDA / "sitio"
PATH_BUNDLE = SALIDA / "sitio_latest.json"
PATH_REGISTRO = SALIDA / "paginas_seo.json"
PATH_RESENAS = RAIZ / "local" / "reseñas_consolidadas4.xlsx"
DOMINIO = "https://buscafes.com.ar"
CONTENEDOR_PUBLICO = "contbuscafe"
BLOB_BUNDLE = "seo/sitio_latest.json"
CONTENEDOR_RESPALDOS = "respaldos"   # privado: las reseñas no van al contenedor público del geojson

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre"]

env = Environment(loader=FileSystemLoader(AQUI / "templates"), autoescape=select_autoescape(["html"]),
                  undefined=StrictUndefined, trim_blocks=False, lstrip_blocks=False)


def fecha_texto(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def migas(*pares):
    return [{"nombre": n, "ruta": r} for n, r in (("Inicio", "/"),) + pares]


def jsonld_migas(m):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i, "name": x["nombre"], "item": DOMINIO + x["ruta"]}
                                for i, x in enumerate(m, 1)]}


# ---------------------------------------------------------------- páginas
def md_simple_a_html(texto):
    """Párrafos separados por línea en blanco; '## ' = subtítulo. Sin HTML crudo."""
    texto = re.sub(r"<!--.*?-->", "", texto, flags=re.S).strip()
    bloques = []
    for b in re.split(r"\n\s*\n", texto):
        b = b.strip()
        if not b or b == "BORRADOR":
            continue
        if b.startswith("## "):
            bloques.append(f"<h2>{html.escape(b[3:].strip())}</h2>")
        else:
            bloques.append(f"<p>{html.escape(' '.join(b.split()))}</p>")
    return "\n".join(bloques)


def pagina_como_funciona():
    texto = (AQUI / "como_funciona.md").read_text(encoding="utf-8")
    borrador = re.search(r"^BORRADOR\s*$", texto, re.M) is not None
    m = migas(("Cómo funciona", "/como-funciona"))
    return {
        "ruta": "/como-funciona", "tipo": "metodologia", "plantilla": "metodologia.html",
        "indexable": not borrador,
        "titulo": "Cómo funciona buscafes: datos, etiquetas y cobertura",
        "descripcion": "De dónde salen los datos de buscafes, cómo se generan las etiquetas de cada café, "
                       "qué cuenta como evidencia y qué limitaciones tiene.",
        "migas": m,
        "jsonld": lambda fecha: [jsonld_migas(m), {
            "@context": "https://schema.org", "@type": "AboutPage", "name": "Cómo funciona buscafes",
            "url": DOMINIO + "/como-funciona", "inLanguage": "es-AR", "dateModified": fecha}],
        "contexto": {"h1": "Cómo funciona buscafes", "cuerpo_html": md_simple_a_html(texto)},
    }


def armar_paginas():
    """Tarea 3: solo la metodología. La Tarea 4 suma categorías, barrios y fichas."""
    return [pagina_como_funciona()]


# ---------------------------------------------------------------- render + fecha honesta
def render(p, fecha, footer_grupos):
    ctx = dict(p["contexto"], titulo=p["titulo"], descripcion=p["descripcion"], dominio=DOMINIO,
               ruta=p["ruta"], indexable=p["indexable"], migas=p["migas"], footer_grupos=footer_grupos,
               jsonld=p["jsonld"](fecha) if fecha else [], fecha=fecha,
               fecha_texto=fecha_texto(fecha) if fecha else "")
    return env.get_template(p["plantilla"]).render(**ctx)


def footer_de(paginas):
    grupos = []
    for tipo, titulo in (("categoria", "Guías por categoría"), ("barrio", "Guías por barrio")):
        links = [{"href": p["ruta"], "texto": p.get("texto_link", p["titulo"])}
                 for p in paginas if p["tipo"] == tipo and p["indexable"]]
        if links:
            grupos.append({"titulo": titulo, "links": links})
    return grupos


def construir():
    paginas = armar_paginas()
    registro = json.loads(PATH_REGISTRO.read_text(encoding="utf-8")) if PATH_REGISTRO.exists() else {}
    footer = footer_de(paginas)
    hoy = date.today().isoformat()

    DIR_SITIO.mkdir(parents=True, exist_ok=True)
    salida, nuevo_registro = {}, {}
    for p in paginas:
        # el hash va sobre el render con fecha fija: si solo cambiara la fecha, no es un cambio
        h = hashlib.sha256(render(p, "2000-01-01", footer).encode("utf-8")).hexdigest()
        previo = registro.get(p["ruta"], {})
        fecha = previo["fecha"] if previo.get("hash") == h else hoy
        html_final = render(p, fecha, footer)
        salida[p["ruta"]] = html_final
        nuevo_registro[p["ruta"]] = {"hash": h, "fecha": fecha, "indexable": p["indexable"],
                                     "tipo": p["tipo"], "titulo": p["titulo"]}
        (DIR_SITIO / (p["ruta"].strip("/").replace("/", "__") + ".html")).write_text(html_final, encoding="utf-8")
        estado = "sin cambios" if previo.get("hash") == h else ("nueva" if not previo else "CAMBIÓ")
        print(f"  {p['ruta']:40} {estado:11} fecha {fecha}  {'index' if p['indexable'] else 'noindex'}")

    plantilla_404 = {"ruta": "/404", "tipo": "404", "plantilla": "404.html", "indexable": False,
                     "titulo": "Página no encontrada - Buscafes", "descripcion": "Esta página no existe.",
                     "migas": [], "jsonld": lambda f: [], "contexto": {}}
    indexables = [r for r, v in nuevo_registro.items() if v["indexable"]]
    sitemap = ('<?xml version="1.0" encoding="UTF-8"?>\n'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               f'  <url><loc>{DOMINIO}/</loc></url>\n'
               + "".join(f'  <url><loc>{DOMINIO}{r}</loc><lastmod>{nuevo_registro[r]["fecha"]}</lastmod></url>\n'
                         for r in sorted(indexables))
               + "</urlset>\n")
    llms = env.get_template("llms.txt").render(
        dominio=DOMINIO, n_cafes=n_cafes_publicables(), fecha_texto=fecha_texto(hoy),
        categorias=[dict(v, ruta=r) for r, v in nuevo_registro.items() if v["tipo"] == "categoria" and v["indexable"]],
        barrios=[dict(v, ruta=r) for r, v in nuevo_registro.items() if v["tipo"] == "barrio" and v["indexable"]])

    bundle = {"version": 1, "generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "paginas": salida, "redirecciones": {}, "gone": [],
              "html_404": render(plantilla_404, None, footer), "sitemap": sitemap, "llms": llms,
              "footer": [l for g in footer for l in g["links"]],
              "fichas": [p["slug"] for p in paginas if p["tipo"] == "cafe"]}
    PATH_BUNDLE.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    PATH_REGISTRO.write_text(json.dumps(nuevo_registro, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Bundle: {len(salida)} páginas ({len(indexables)} indexables) -> {PATH_BUNDLE}")


def n_cafes_publicables():
    """Cafeterías publicables (tipo café + editado_manual), para llms.txt. Sale de la Tarea 1."""
    final, snap = SALIDA / "clasif_final.json", SALIDA / "firestore_cafes.json"
    if not (final.exists() and snap.exists()):
        return "~2.400"
    tipos = json.loads(final.read_text(encoding="utf-8"))
    s = json.loads(snap.read_text(encoding="utf-8"))
    n = sum(1 for pid, d in s.items() if (tipos.get(pid, {}).get("tipo") == "cafe") or d.get("editado_manual"))
    return f"{n:,}".replace(",", ".")


# ---------------------------------------------------------------- Blob
def _conn_str():
    c = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if not c:
        env_file = Path.home() / ".env"
        if env_file.exists():
            for linea in env_file.read_text(encoding="utf-8").splitlines():
                if linea.startswith("AZURE_STORAGE_CONNECTION_STRING="):
                    c = linea.split("=", 1)[1].strip().strip('"')
    if not c:
        raise SystemExit("Falta AZURE_STORAGE_CONNECTION_STRING (variable de entorno o C:\\Users\\Lucas\\.env)")
    return c


def publicar():
    from azure.storage.blob import BlobServiceClient, ContentSettings
    payload = gzip.compress(PATH_BUNDLE.read_bytes())
    svc = BlobServiceClient.from_connection_string(_conn_str())
    svc.get_blob_client(CONTENEDOR_PUBLICO, BLOB_BUNDLE).upload_blob(
        payload, overwrite=True, content_settings=ContentSettings(
            content_type="application/json", content_encoding="gzip", cache_control="no-cache"))
    print(f"Subido {CONTENEDOR_PUBLICO}/{BLOB_BUNDLE} ({len(payload) // 1024} KB gzip). "
          f"Falta: POST /admin/recargar-seo o reiniciar la app.")


def respaldar_resenas():
    from azure.storage.blob import BlobServiceClient
    svc = BlobServiceClient.from_connection_string(_conn_str())
    cont = svc.get_container_client(CONTENEDOR_RESPALDOS)
    if not cont.exists():
        cont.create_container()   # sin public_access: privado
    if cont.get_container_properties().public_access:
        raise SystemExit(f"El contenedor '{CONTENEDOR_RESPALDOS}' es público: no subo las reseñas ahí.")
    nombre = f"resenas_consolidadas4_{datetime.now():%Y%m%d_%H%M}.xlsx"
    with PATH_RESENAS.open("rb") as f:
        cont.upload_blob(nombre, f, overwrite=False)
    print(f"Respaldo: {CONTENEDOR_RESPALDOS}/{nombre}")


if __name__ == "__main__":
    pasos = {"construir": construir, "publicar": publicar, "respaldar-resenas": respaldar_resenas}
    if len(sys.argv) != 2 or sys.argv[1] not in pasos:
        raise SystemExit(f"Uso: python seo/generar_paginas_seo.py {'|'.join(pasos)}")
    pasos[sys.argv[1]]()
