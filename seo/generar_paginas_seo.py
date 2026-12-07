# -*- coding: utf-8 -*-
"""
Pipeline offline de las páginas SEO: arma, renderiza y publica el bundle que sirve seo_servidor.py.

  python seo/generar_paginas_seo.py construir [--textos placeholder|estimar|real] [--max-usd 3] [--refrescar]
                                                -> local/seo/sitio/ (un .html por página, para revisar),
                                                   local/seo/sitio_latest.json (bundle) y
                                                   local/seo/paginas_seo.json (registro: hash, fecha, indexable)
  python seo/generar_paginas_seo.py publicar    -> sube el bundle a Blob (contbuscafe/seo/sitio_latest.json, gzip).
                                                   Después: POST /admin/recargar-seo (o reiniciar la app).
  python seo/generar_paginas_seo.py respaldar-resenas
                                                -> copia reseñas_consolidadas5.xlsx al contenedor PRIVADO 'respaldos'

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
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
SALIDA = RAIZ / "local" / "seo"
DIR_SITIO = SALIDA / "sitio"
PATH_BUNDLE = SALIDA / "sitio_latest.json"
PATH_REGISTRO = SALIDA / "paginas_seo.json"
PATH_RESENAS = RAIZ / "local" / "reseñas_consolidadas5.xlsx"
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


def pagina_como_funciona(datos_ciudad, fecha_res):
    texto = (AQUI / "como_funciona.md").read_text(encoding="utf-8")
    # cifras vivas: {n_cafes}, {n_barrios}, {n_resenas}, {mediana_resenas}, {fecha_resenas}
    miles = lambda n: f"{n:,}".replace(",", ".")
    for k, v in {"n_cafes": miles(datos_ciudad["n"]), "n_barrios": str(datos_ciudad["n_barrios"]),
                 "n_resenas": miles(datos_ciudad["n_resenas"]), "mediana_resenas": str(datos_ciudad["mediana_resenas"]),
                 "fecha_resenas": fecha_texto(fecha_res)}.items():
        texto = texto.replace("{" + k + "}", v)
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


def armar_paginas(red, registro, refrescar=False):
    """Categorías y barrios de categorias_seo.yml, fichas de todos los cafés enlazados desde ellas,
    metodología, y 301/410 para fichas que existían y ya no. Devuelve (paginas, redirecciones, gone)."""
    import yaml
    import datos_seo as D
    import paginas_seo as P
    cfg = yaml.safe_load((AQUI / "categorias_seo.yml").read_text(encoding="utf-8"))
    cafes, todos, fecha_res, res = D.cargar(refrescar)
    barrios_con_pagina = {b["nombre"]: b["slug"] for b in cfg.get("barrios") or []}

    selecciones = {c["slug"]: D.seleccionar_categoria(c, cafes) for c in cfg.get("categorias") or []}
    paginas = []
    for c in cfg.get("categorias") or []:
        if len(selecciones[c["slug"]]) < c.get("min_cafes", 5):   # puerta: si no llega, no se genera
            print(f"  /cafes/{c['slug']}: {len(selecciones[c['slug']])} cafés < min_cafes, no se genera")
            continue
        paginas.append(P.pagina_categoria(c, selecciones[c["slug"]], cafes, red, fecha_res, barrios_con_pagina))
    for b in cfg.get("barrios") or []:
        datos = D.datos_barrio(b, cafes, selecciones)
        if datos["n"] < b.get("min_cafes", 5):
            print(f"  /barrio/{b['slug']}: {datos['n']} cafés < min_cafes, no se genera")
            continue
        paginas.append(P.pagina_barrio(b, datos, cfg.get("categorias") or [], red, fecha_res))

    # fichas: todo café enlazado desde una categoría o barrio
    enlazados = {c["id"]: c for p in paginas for c in p["cafes"]}
    # ex fichas de cafés que se dieron de baja por no figurar en Google: siguen con aviso (HTTP 200)
    redirecciones, gone = {}, []
    por_slug = {d.get("slug"): (pid, d) for pid, d in todos.items() if d.get("slug")}
    for ruta, v in registro.items():
        if v.get("tipo") != "cafe" or ruta[len("/cafe/"):] in {c["slug"] for c in enlazados.values()}:
            continue
        pid, d = por_slug.get(ruta[len("/cafe/"):], (None, {}))
        destino = todos.get(d.get("redirige_a") or "", {})
        if destino.get("slug"):
            redirecciones[ruta] = f"/cafe/{destino['slug']}"
        elif d.get("baja_motivo") == "google_404" or d.get("cerrado"):
            enlazados[pid] = D.armar_cafe(pid, d, res)
        elif pid is None or d.get("tipo_establecimiento") not in (None, "cafe") or d.get("baja_motivo") == "no_cafeteria":
            gone.append(ruta)
        # otro caso (p. ej. sigue activo pero salió de las listas): la ficha se sigue generando
        elif d.get("activo"):
            enlazados[pid] = D.armar_cafe(pid, d, res)

    membresias = {}
    for c in cfg.get("categorias") or []:
        for x in selecciones[c["slug"]]:
            membresias.setdefault(x["cafe"]["id"], []).append(
                {"nombre": c["texto_link"], "url": f"/cafes/{c['slug']}", "cifra": f"en {x['k']} de {x['n']} reseñas"})
    fichas_ids = set(enlazados)
    for pid, c in sorted(enlazados.items(), key=lambda kv: kv[1]["slug"]):
        paginas.append(P.pagina_cafe(c, cafes, membresias.get(pid, []), fichas_ids, barrios_con_pagina, red,
                                     fecha_res, cfg["fichas"]))
    guias = [p for p in paginas if p["tipo"] in ("categoria", "barrio")]
    datos_ciudad = D.datos_ciudad(cfg["ciudad"], cafes, selecciones, cfg.get("categorias") or [])
    paginas.append(P.pagina_ciudad(cfg["ciudad"], datos_ciudad, guias, fecha_res))
    paginas.append(pagina_como_funciona(datos_ciudad, fecha_res))
    return paginas, redirecciones, gone


# ---------------------------------------------------------------- render + fecha honesta
def render(p, fecha, footer_grupos):
    contexto = p["contexto"]() if callable(p["contexto"]) else p["contexto"]
    ctx = dict(contexto, titulo=p["titulo"], descripcion=p["descripcion"], dominio=DOMINIO,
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


def construir(modo="placeholder", max_usd=3.0, refrescar=False, limite=None):
    """modo: placeholder (sin API) | estimar (solo cuenta tokens) | real (redacta con la API)."""
    sys.path.insert(0, str(AQUI))
    from redaccion import Redactor
    registro = json.loads(PATH_REGISTRO.read_text(encoding="utf-8")) if PATH_REGISTRO.exists() else {}
    red = Redactor(modo=modo, max_usd=max_usd)
    paginas, redirecciones, gone = armar_paginas(red, registro, refrescar)
    red.ejecutar(limite=limite)
    print(f"Redacción ({modo}): {red.resumen()}")
    if modo == "estimar":
        return
    for clave, tipo, nombre, motivo in red.fallidos:
        print(f"  ! texto inválido [{tipo}] {nombre}: {motivo}")

    footer = footer_de(paginas)
    hoy = date.today().isoformat()
    DIR_SITIO.mkdir(parents=True, exist_ok=True)
    for f in DIR_SITIO.glob("*.html"):
        f.unlink()
    salida, nuevo_registro, cambios = {}, {}, Counter()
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
        estado = "sin cambios" if previo.get("hash") == h else ("nueva" if not previo else "cambió")
        cambios[estado] += 1
        if p["tipo"] != "cafe":
            print(f"  {p['ruta']:45} {estado:11} fecha {fecha}  {'index' if p['indexable'] else 'noindex'}")
    for ruta in gone:
        nuevo_registro[ruta] = dict(registro[ruta], estado="410")
    for ruta, destino in redirecciones.items():
        nuevo_registro[ruta] = dict(registro[ruta], estado="301", destino=destino)

    plantilla_404 = {"ruta": "/404", "tipo": "404", "plantilla": "404.html", "indexable": False,
                     "titulo": "Página no encontrada - Buscafes", "descripcion": "Esta página no existe.",
                     "migas": [], "jsonld": lambda f: [], "contexto": {}}
    indexables = [r for r in salida if nuevo_registro[r]["indexable"]]
    sitemap = ('<?xml version="1.0" encoding="UTF-8"?>\n'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               f'  <url><loc>{DOMINIO}/</loc></url>\n'
               + "".join(f'  <url><loc>{DOMINIO}{r}</loc><lastmod>{nuevo_registro[r]["fecha"]}</lastmod></url>\n'
                         for r in sorted(indexables))
               + "</urlset>\n")
    llms = env.get_template("llms.txt").render(
        dominio=DOMINIO, n_cafes=n_cafes_publicables(), fecha_texto=fecha_texto(hoy),
        ciudad=[dict(v, ruta=r) for r, v in nuevo_registro.items() if v["tipo"] == "ciudad"],
        categorias=[dict(v, ruta=r) for r, v in nuevo_registro.items() if v["tipo"] == "categoria" and v["indexable"]],
        barrios=[dict(v, ruta=r) for r, v in nuevo_registro.items() if v["tipo"] == "barrio" and v["indexable"]])

    bundle = {"version": 1, "generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "paginas": salida, "redirecciones": redirecciones, "gone": gone,
              "html_404": render(plantilla_404, None, footer), "sitemap": sitemap, "llms": llms,
              "footer": [l for g in footer for l in g["links"]],
              "fichas": [p["slug"] for p in paginas if p["tipo"] == "cafe"]}
    PATH_BUNDLE.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    PATH_REGISTRO.write_text(json.dumps(nuevo_registro, ensure_ascii=False, indent=1), encoding="utf-8")
    reporte_revision(paginas, red)
    print(f"Páginas: {dict(cambios)} | 301: {len(redirecciones)} | 410: {len(gone)}")
    print(f"Bundle: {len(salida)} páginas ({len(indexables)} indexables) -> {PATH_BUNDLE}")


def reporte_revision(paginas, red):
    """Tarea 5: top de cada página con sección, cifras y evidencia. Lleva fragmentos de reseñas,
    así que queda en local/ (no se versiona ni se publica)."""
    import csv
    filas = [dict(r, indexable=p["indexable"]) for p in paginas for r in p.get("revision", [])]
    invalidos = {nombre for _, _, nombre, _ in red.fallidos}
    for f in filas:
        f["texto_invalido"] = f["nombre"] in invalidos
    if not filas:
        return
    with (SALIDA / "reporte_revision.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    print(f"Reporte de revisión: {len(filas)} filas -> {SALIDA / 'reporte_revision.csv'}")


def n_cafes_publicables():
    """Cafés que pueden aparecer en las guías (mismo universo que las páginas)."""
    import datos_seo as D
    cafes, *_ = D.cargar()
    return f"{sum(1 for c in cafes.values() if not c['cerrado']):,}".replace(",", ".")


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
    nombre = f"resenas_consolidadas5_{datetime.now():%Y%m%d_%H%M}.xlsx"
    with PATH_RESENAS.open("rb") as f:
        cont.upload_blob(nombre, f, overwrite=False)
    print(f"Respaldo: {CONTENEDOR_RESPALDOS}/{nombre}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("paso", choices=["construir", "publicar", "respaldar-resenas"])
    ap.add_argument("--textos", choices=["placeholder", "estimar", "real"], default="placeholder",
                    help="construir: placeholder (sin API), estimar (cuenta tokens) o real")
    ap.add_argument("--max-usd", type=float, default=3.0)
    ap.add_argument("--refrescar", action="store_true", help="vuelve a leer Firestore")
    ap.add_argument("--limite", type=int, help="modo prueba: redacta solo N textos nuevos")
    a = ap.parse_args()
    if a.paso == "construir":
        construir(a.textos, a.max_usd, a.refrescar, a.limite)
    elif a.paso == "publicar":
        publicar()
    else:
        respaldar_resenas()
