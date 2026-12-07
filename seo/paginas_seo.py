# -*- coding: utf-8 -*-
"""
Armado de las páginas de categoría, barrio y ficha a partir de categorias_seo.yml.

Cada página es un dict con ruta, tipo, plantilla, indexable, titulo, descripcion, migas,
jsonld(fecha) y contexto (callable: se evalúa después de que el Redactor ejecutó los textos).
Las cifras salen de datos_seo; el Redactor solo pone la prosa.
"""
import re
from collections import Counter, defaultdict

import datos_seo as D

DOMINIO = "https://buscafes.com.ar"
DIAS_SCHEMA = {"lunes": "Monday", "martes": "Tuesday", "miercoles": "Wednesday", "jueves": "Thursday",
               "viernes": "Friday", "sabado": "Saturday", "domingo": "Sunday"}
AVISO_CERRADO = "Este café cerró."
AVISO_404 = "Este café ya no figura en Google Maps; puede haber cerrado."


def pct(x):
    if 0 < x < 0.1:   # 13 de 2.355 es 0,6%, no "1%"
        return f"{x * 100:.1f}%".replace(".", ",")
    return f"{round(x * 100)}%"


def miles(n):
    return f"{n:,}".replace(",", ".")


def url_ficha(c):
    return f"/cafe/{c['slug']}"


def url_mapa(c):
    return f"/?cafe={c['id']}"


RAIZ_GUIAS = ("Cafés en Buenos Aires", "/cafes")   # todas las guías cuelgan de la página resumen


def migas(*pares):
    return [{"nombre": n, "ruta": r} for n, r in (("Inicio", "/"), RAIZ_GUIAS) + pares]


def jsonld_migas(m):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i, "name": x["nombre"], "item": DOMINIO + x["ruta"]}
                                for i, x in enumerate(m, 1)]}


def jsonld_coleccion(ruta, titulo, descripcion, items, faq, m, fecha):
    return [
        {"@context": "https://schema.org", "@type": "CollectionPage", "name": titulo, "description": descripcion,
         "url": DOMINIO + ruta, "inLanguage": "es-AR", "dateModified": fecha,
         "isPartOf": {"@type": "WebSite", "name": "Buscafes", "url": DOMINIO + "/"},
         "mainEntity": {"@type": "ItemList", "numberOfItems": len(items),
                        "itemListElement": [{"@type": "ListItem", "position": i, "name": c["nombre"],
                                             "url": DOMINIO + url_ficha(c)} for i, c in enumerate(items, 1)]}},
        jsonld_migas(m),
        {"@context": "https://schema.org", "@type": "FAQPage",
         "mainEntity": [{"@type": "Question", "name": f["pregunta"],
                         "acceptedAnswer": {"@type": "Answer", "text": f["respuesta"]}} for f in faq]},
    ]


def lista_nombres(cafes, maximo=5):
    nombres = [c["nombre"] for c in cafes[:maximo]]
    if len(nombres) <= 1:
        return "".join(nombres)
    return ", ".join(nombres[:-1]) + " y " + nombres[-1]


# ---------------------------------------------------------------- categoría
def pagina_categoria(cfg, incluidos, cafes, red, fecha_res, barrios_con_pagina):
    n_total = len(cafes)
    k = len(incluidos)
    tope = cfg.get("max_con_parrafo", 40)
    por_barrio = Counter(x["cafe"].get("barrio") for x in incluidos)
    total_barrio = Counter(c.get("barrio") for c in cafes.values())
    top_barrio, top_n = por_barrio.most_common(1)[0]
    # barrio con mayor proporción (al menos 20 cafés relevados y 2 en la categoría: 1 de 60 no es un dato)
    prop = sorted(((por_barrio[b] / total_barrio[b], b) for b in por_barrio
                   if total_barrio[b] >= 20 and por_barrio[b] >= 2), reverse=True)

    def cifra(x):
        return f"en {x['k']} de {x['n']} reseñas"

    items = []
    for pos, x in enumerate(incluidos, 1):
        c = x["cafe"]
        cifras = {"reseñas que lo mencionan": cifra(x)}
        for e, v in x["extras"].items():
            if v:
                cifras[f"reseñas que mencionan {e}"] = f"en {v} de {x['n']} reseñas"
        clave = None
        if pos <= tope:
            relevantes = [c["reseñas"][i] for i in x["ev"]]
            clave = red.pedir("categoria", c, relevantes + [r for r in c["reseñas"] if r not in relevantes][:3],
                              cifras, atributo=cfg["atributo"])
        items.append({"x": x, "c": c, "pos": pos, "clave": clave, "cifra": cifra(x)})

    nombres_sec = {s["id"]: s for s in cfg["secciones"]}
    m = migas((cfg["h1"], f"/cafes/{cfg['slug']}"))

    # dato propio: de los términos de `terminos_destacados`, el que aparece en más cafés
    terminos = Counter()
    for patron, etiqueta in (cfg.get("terminos_destacados") or {}).items():
        terminos[etiqueta] = sum(1 for x in incluidos
                                 if any(re.search(patron, D.norm(x["cafe"]["reseñas"][i])) for i in x["ev"]))
    termino_top = terminos.most_common(1)[0] if terminos and terminos.most_common(1)[0][1] else None

    intro = (f"Encontramos {k} cafés de Buenos Aires con evidencia directa de {cfg['atributo']} en sus reseñas: "
             f"{pct(k / n_total)} de los {miles(n_total)} cafés relevados. {top_barrio} concentra {top_n}")
    intro += f"; en proporción, {prop[0][1]} lidera con {pct(prop[0][0])} de sus cafés." if prop else "."
    extras_tot = {e: sum(1 for x in incluidos if x["extras"].get(e)) for e in (cfg.get("extras") or {})}

    faq = [
        {"pregunta": f"¿Cuántos cafés para {cfg['atributo']} hay en Buenos Aires?" if cfg["slug"] == "para-trabajar"
         else f"¿Cuántos cafés con {cfg['atributo']} hay en Buenos Aires?",
         "respuesta": f"Buscafes encontró {k} cafés con al menos {cfg['min_resenas']} reseñas distintas que lo "
                      f"mencionan, sobre {miles(n_total)} cafés relevados. Los primeros de la lista son "
                      f"{lista_nombres([i['c'] for i in items], 3)}."},
        {"pregunta": f"¿En qué barrio hay más cafés {('para ' + cfg['atributo']) if cfg['slug'] == 'para-trabajar' else 'con ' + cfg['atributo']}?",
         "respuesta": f"{top_barrio}, con {top_n} de los {k}."
                      + (f" En proporción, {prop[0][1]}: {pct(prop[0][0])} de sus cafés relevados." if prop else "")},
    ]
    if termino_top:
        faq.append({"pregunta": cfg.get("pregunta_terminos", "¿Qué es lo que más mencionan las reseñas?"),
                    "respuesta": f"{termino_top[0][0].upper() + termino_top[0][1:]}: aparece en reseñas de "
                                 f"{termino_top[1]} de los {k} cafés."})
    for e, v in extras_tot.items():
        if v:
            faq.append({"pregunta": f"¿Qué cafés para {cfg['atributo']} tienen {e}?",
                        "respuesta": f"{v} de los {k} cafés tienen reseñas que mencionan {e}, por ejemplo "
                                     f"{lista_nombres([x['cafe'] for x in incluidos if x['extras'].get(e)], 3)}."})
    faq = faq[:3]

    def contexto():
        def item(i):
            c = i["c"]
            par = red.texto(i["clave"], "categoria").get("parrafo", "") if i["clave"] else ""
            return {"url": url_ficha(c), "nombre": c["nombre"], "barrio": c.get("barrio"), "cifra": i["cifra"],
                    "parrafo": par, "cerrado": c["cerrado"], "aviso_corto": "cerrado"}
        con_par = [i for i in items if i["clave"]]
        secciones = []
        for sid in [s["id"] for s in cfg["secciones"]]:
            its = [i for i in con_par if i["x"]["seccion"] == sid]
            if its:
                s = nombres_sec[sid]
                secciones.append({"id": sid, "nombre": s["nombre"] or "Los cafés", "intro": s.get("intro", ""),
                                  "cafes": [item(i) for i in its], "inicio": 1})
        resto_por_barrio = defaultdict(list)
        for i in items:
            if not i["clave"]:
                resto_por_barrio[i["c"].get("barrio")].append(item(i))
        resto = [{"barrio": b, "cafes": v} for b, v in sorted(resto_por_barrio.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
        distribucion = [{"barrio": b, "n": v, "pct": pct(v / total_barrio[b]),
                         "url": f"/barrio/{barrios_con_pagina[b]}" if b in barrios_con_pagina else None}
                        for b, v in por_barrio.most_common()]
        return {"h1": cfg["h1"], "intro": intro, "criterio": cfg["criterio"],
                "fecha_resenas_texto": _fecha_texto(fecha_res), "secciones": secciones, "resto": resto,
                "resto_n": sum(len(b["cafes"]) for b in resto), "distribucion": distribucion, "faq": faq}

    ruta = f"/cafes/{cfg['slug']}"
    return {"ruta": ruta, "tipo": "categoria", "plantilla": "categoria.html",
            "indexable": k >= cfg.get("min_cafes", 5), "titulo": cfg["titulo"], "texto_link": cfg["texto_link"],
            "descripcion": cfg["descripcion"], "migas": m,
            "jsonld": lambda f: jsonld_coleccion(ruta, cfg["titulo"], cfg["descripcion"],
                                                 [x["cafe"] for x in incluidos], faq, m, f),
            "contexto": contexto, "cafes": [x["cafe"] for x in incluidos],
            "revision": [{"pagina": ruta, "pos": i["pos"], "id": i["c"]["id"], "nombre": i["c"]["nombre"],
                          "barrio": i["c"].get("barrio"), "seccion": i["x"]["seccion"], "cifra": i["cifra"],
                          "score": round(i["x"]["score"], 3), "alertas": i["x"]["alertas"],
                          "evidencia": " | ".join(_fragmento(i["c"]["reseñas"][j], cfg) for j in i["x"]["ev"][:3])}
                         for i in items]}


def _fragmento(reseña, cfg, ancho=60):
    """Fragmento alrededor del match, solo para el reporte de revisión interno (no se publica)."""
    t = D.norm(reseña)
    for s in cfg["secciones"]:
        mt = re.search(s["directas"], t)
        if mt:
            return "…" + t[max(0, mt.start() - ancho):mt.end() + ancho] + "…"
    return t[:2 * ancho]


def _fecha_texto(iso):
    from generar_paginas_seo import fecha_texto
    return fecha_texto(iso)


# ---------------------------------------------------------------- barrio
def pagina_barrio(cfg, datos, cats_cfg, red, fecha_res):
    n = datos["n"]
    tope = cfg.get("max_con_parrafo", 40)
    en_cat = defaultdict(list)
    for slug, v in datos["categorias"].items():
        for x in v["cafes"]:
            en_cat[x["cafe"]["id"]].append(slug)
    nombre_cat = {c["slug"]: c["texto_link"] for c in cats_cfg}

    def etiquetas(c):
        e = ["De especialidad"] if c.get("especialidad") else []
        return " · ".join(e + [nombre_cat[s] for s in en_cat[c["id"]]])

    items = []
    for pos, c in enumerate(datos["cafes"], 1):
        clave = None
        if pos <= tope and c["reseñas"]:
            cifras = {f"reseñas guardadas": f"{len(c['reseñas'])}"}
            for texto, k in (D.atributos_ficha(c)["destaca"] or [])[:3]:
                cifras[texto] = f"en {k} de {len(c['reseñas'])} reseñas"
            clave = red.pedir("barrio", c, c["reseñas"], cifras)
        items.append({"c": c, "clave": clave})

    prods = ", ".join(f"{p} ({k} cafés)" for p, k in datos["productos"][:4])
    cats = datos["categorias"]
    distinto = []
    if datos["pct_esp"] > datos["pct_esp_ciudad"]:
        distinto.append(f"más cafés de especialidad que el promedio de la ciudad ({pct(datos['pct_esp'])} contra "
                        f"{pct(datos['pct_esp_ciudad'])})")
    for slug, v in cats.items():
        if v["n"] and v["pct"] > v["pct_ciudad"]:
            distinto.append(f"más cafés {nombre_cat[slug].lower().replace('cafés ', '')} que el promedio "
                            f"({pct(v['pct'])} contra {pct(v['pct_ciudad'])})")
    intro = (f"Relevamos {n} cafés en {cfg['nombre']}: {datos['esp']} de especialidad ({pct(datos['pct_esp'])}). "
             f"En las reseñas, los productos que más aparecen como destacados son {prods}.")
    if distinto:
        intro += f" Lo distingue: {'; '.join(distinto)}."
    subz = cfg.get("subzonas") or []
    subzonas_texto = (f"La guía cubre todo el barrio, incluyendo {', '.join(subz[:-1])} y {subz[-1]}." if subz else "")

    faq = [{"pregunta": f"¿Cuántos cafés de especialidad hay en {cfg['nombre']}?",
            "respuesta": f"{datos['esp']} de los {n} cafés relevados en {cfg['nombre']} son de especialidad "
                         f"({pct(datos['pct_esp'])}; en toda la ciudad, {pct(datos['pct_esp_ciudad'])})."}]
    for slug, v in cats.items():
        if v["n"]:
            faq.append({"pregunta": f"¿Hay {nombre_cat[slug].lower()} en {cfg['nombre']}?",
                        "respuesta": f"Sí: {v['n']} según sus reseñas, como {lista_nombres([x['cafe'] for x in v['cafes']], 3)}."})
    faq = faq[:3]
    m = migas((f"Cafés en {cfg['nombre']}", f"/barrio/{cfg['slug']}"))

    def contexto():
        def item(i):
            c = i["c"]
            par = red.texto(i["clave"], "barrio").get("parrafo", "") if i["clave"] else ""
            return {"url": url_ficha(c), "nombre": c["nombre"], "etiquetas": etiquetas(c), "parrafo": par,
                    "cerrado": c["cerrado"], "aviso_corto": "cerrado"}
        return {"h1": cfg["h1"], "barrio": cfg["nombre"], "intro": intro, "subzonas_texto": subzonas_texto,
                "fecha_resenas_texto": _fecha_texto(fecha_res),
                "items": [item(i) for i in items if i["clave"]],
                "resto": [item(i) for i in items if not i["clave"]],
                "categorias": [{"nombre": nombre_cat[s], "url": f"/cafes/{s}",
                                "texto": f"{v['n']} en {cfg['nombre']} ({pct(v['pct'])} de sus cafés)"}
                               for s, v in cats.items() if v["n"]],
                "faq": faq}

    ruta = f"/barrio/{cfg['slug']}"
    return {"ruta": ruta, "tipo": "barrio", "nombre_barrio": cfg["nombre"], "plantilla": "barrio.html", "indexable": n >= cfg.get("min_cafes", 5),
            "titulo": cfg["titulo"], "texto_link": cfg["texto_link"], "descripcion": cfg["descripcion"], "migas": m,
            "jsonld": lambda f: jsonld_coleccion(ruta, cfg["titulo"], cfg["descripcion"], datos["cafes"], faq, m, f),
            "contexto": contexto, "cafes": datos["cafes"],
            "revision": [{"pagina": ruta, "pos": p, "id": i["c"]["id"], "nombre": i["c"]["nombre"],
                          "barrio": cfg["nombre"], "seccion": etiquetas(i["c"]), "cifra": f"{len(i['c']['reseñas'])} reseñas",
                          "score": round(i["c"]["score_bayes"], 3), "alertas": "", "evidencia": ""}
                         for p, i in enumerate(items, 1)]}


# ---------------------------------------------------------------- ficha
def pagina_cafe(c, cafes, membresias, fichas_ids, barrios_con_pagina, red, fecha_res, cfg_fichas):
    n = len(c["reseñas"])
    attrs = D.atributos_ficha(c)
    lista_attrs = [{"texto": t, "k": k} for g in ("destaca", "ambiente", "ocasiones") for t, k in attrs[g]]
    cifras = {"reseñas guardadas": str(n)}
    for t, k in [(a["texto"], a["k"]) for a in lista_attrs] + list(attrs["alertas"]):
        cifras[t] = f"en {k} de {n} reseñas"
    for m_ in membresias:
        cifras[m_["nombre"]] = m_["cifra"]
    clave = red.pedir("ficha", c, c["reseñas"], cifras) if n else None
    con_cifra = len(lista_attrs) + len(membresias)
    indexable = (n >= cfg_fichas["min_resenas_indexable"] and con_cifra >= cfg_fichas["min_atributos_indexable"]
                 and not c["cerrado"])
    barrio = c.get("barrio") or ""
    ruta = url_ficha(c)
    m = migas(*([(f"Cafés en {barrio}", f"/barrio/{barrios_con_pagina[barrio]}")] if barrio in barrios_con_pagina else [])
              + [(c["nombre"], ruta)])
    cerc = []
    for dist, o in D.cercanos(c, cafes, cfg_fichas.get("cercanos", 5)):
        cerc.append({"nombre": o["nombre"], "url": url_ficha(o) if o["id"] in fichas_ids else url_mapa(o),
                     "distancia": f"{round(dist / 10) * 10} m" if dist < 1000 else f"{dist / 1000:.1f} km".replace(".", ",")})
    aviso = AVISO_CERRADO if c["cerrado"] else (AVISO_404 if c.get("baja_motivo") == "google_404" else "")
    titulo = f"{c['nombre']}: qué dicen las reseñas | Cafés en {barrio}" if barrio else f"{c['nombre']}: qué dicen las reseñas"
    descripcion = (f"Opiniones de {c['nombre']} ({barrio}) resumidas a partir de {n} reseñas: qué destaca, "
                   f"para qué ocasión sirve y alertas, con cifras.")

    def jsonld(f):
        negocio = {"@context": "https://schema.org", "@type": "CafeOrCoffeeShop", "name": c["nombre"],
                   "url": DOMINIO + ruta,
                   "address": {"@type": "PostalAddress", "streetAddress": (c.get("direccion") or "").split(",")[0],
                               "addressLocality": "Ciudad Autónoma de Buenos Aires", "addressRegion": "CABA",
                               "addressCountry": "AR"},
                   "hasMap": f"https://www.google.com/maps/place/?q=place_id:{c['id']}"}
        if c.get("latitud") is not None:
            negocio["geo"] = {"@type": "GeoCoordinates", "latitude": c["latitud"], "longitude": c["longitud"]}
        horas = [{"@type": "OpeningHoursSpecification", "dayOfWeek": DIAS_SCHEMA[d], "opens": h["open"], "closes": h["close"]}
                 for d, h in sorted((c.get("horarios") or {}).items()) if d in DIAS_SCHEMA and h and h.get("open")]
        if horas and not c["cerrado"]:
            negocio["openingHoursSpecification"] = horas
        if c.get("sitio_web") and str(c["sitio_web"]).startswith("http"):
            negocio["sameAs"] = [c["sitio_web"]]
        return [negocio, jsonld_migas(m)]

    def contexto():
        s = red.texto(clave, "ficha") if clave else {}
        return {"nombre": c["nombre"], "aviso": aviso, "barrio": barrio, "direccion": (c.get("direccion") or "").split(",")[0],
                "especialidad": c.get("especialidad"), "url_maps": f"https://www.google.com/maps/place/?q=place_id:{c['id']}",
                "url_mapa": url_mapa(c), "sitio_web": c["sitio_web"] if str(c.get("sitio_web") or "").startswith("http") else "",
                "n_resenas": n, "fecha_resenas_texto": _fecha_texto(fecha_res),
                "sintesis": {"destaca": s.get("destaca", ""), "ocasion": s.get("ocasion", ""), "alertas": s.get("alertas", "")},
                "atributos": lista_attrs, "categorias": membresias,
                "url_barrio_o_mapa": f"/barrio/{barrios_con_pagina[barrio]}" if barrio in barrios_con_pagina else "/",
                "cercanos": cerc}

    return {"ruta": ruta, "tipo": "cafe", "plantilla": "cafe.html", "indexable": indexable, "slug": c["slug"],
            "titulo": titulo, "descripcion": descripcion, "migas": m, "jsonld": jsonld, "contexto": contexto,
            "revision": [{"pagina": ruta, "pos": "", "id": c["id"], "nombre": c["nombre"], "barrio": barrio,
                          "seccion": "ficha " + ("index" if indexable else "noindex"),
                          "cifra": f"{n} reseñas, {con_cifra} atributos con cifra", "score": "",
                          "alertas": len(attrs["alertas"]), "evidencia": "; ".join(f"{t} ({k})" for t, k in
                                                                                  [(a["texto"], a["k"]) for a in lista_attrs][:5])}]}


# ---------------------------------------------------------------- ciudad (/cafes)
def pagina_ciudad(cfg, datos, paginas_guia, fecha_res):
    """paginas_guia: páginas de categoría y barrio ya armadas (para enlazarlas)."""
    n = datos["n"]
    con_pagina = {p["ruta"]: p for p in paginas_guia if p["indexable"]}
    url_barrio = {p["nombre_barrio"]: p["ruta"] for p in paginas_guia if p["tipo"] == "barrio" and p["ruta"] in con_pagina}
    b1, b2, b3 = (datos["barrios"] + [None] * 3)[:3]
    nb = D.nombre_barrio
    top_esp = datos["top_esp"][0] if datos["top_esp"] else None
    intro = (f"Buscafes tiene relevadas {miles(n)} cafeterías abiertas en los {datos['n_barrios']} barrios de la Ciudad "
             f"de Buenos Aires. {miles(datos['esp'])} son de especialidad ({pct(datos['pct_esp'])}) y "
             f"{miles(datos['n_cadena'])} son locales de cadena ({pct(datos['pct_cadena'])}). "
             f"{nb(b1['nombre'])} es el barrio con más cafés ({b1['n']}), seguido por {nb(b2['nombre'])} ({b2['n']}) "
             f"y {nb(b3['nombre'])} ({b3['n']}).")
    cifras_clave = [
        {"cifra": miles(n), "texto": "cafeterías relevadas"},
        {"cifra": miles(datos["esp"]), "texto": f"de especialidad ({pct(datos['pct_esp'])})"},
        {"cifra": miles(datos["n_cadena"]), "texto": f"locales de cadena ({pct(datos['pct_cadena'])})"},
        {"cifra": miles(datos["n_resenas"]), "texto": "reseñas analizadas"},
    ]
    indep = n - datos["n_cadena"]
    faq = [
        {"pregunta": "¿Cuántas cafeterías hay en Buenos Aires?",
         "respuesta": f"Buscafes tiene relevadas {miles(n)} cafeterías abiertas en la Ciudad de Buenos Aires, repartidas "
                      f"en sus {datos['n_barrios']} barrios. Bares, bodegones y restaurantes no se cuentan."},
        {"pregunta": "¿Qué barrio de Buenos Aires tiene más cafés?",
         "respuesta": f"{nb(b1['nombre'])}, con {b1['n']} cafeterías ({pct(b1['n'] / n)} de la ciudad). Le siguen "
                      f"{nb(b2['nombre'])} ({b2['n']}) y {nb(b3['nombre'])} ({b3['n']})."},
    ]
    if top_esp:
        faq.append({"pregunta": "¿Qué barrio tiene más cafés de especialidad?",
                    "respuesta": f"En cantidad, {nb(max(datos['barrios'], key=lambda b: b['esp'])['nombre'])}. "
                                 f"En proporción (entre barrios con al menos {datos['min_b']} cafés), "
                                 f"{nb(top_esp['nombre'])}: {top_esp['esp']} de sus {top_esp['n']} cafés son de "
                                 f"especialidad ({pct(top_esp['pct_esp'])}, contra {pct(datos['pct_esp'])} en toda la ciudad)."})
    if datos["top_cadenas"]:
        c1 = datos["top_cadenas"][0]
        faq.append({"pregunta": "¿Cuántas cafeterías de Buenos Aires son de cadena?",
                    "respuesta": f"{miles(datos['n_cadena'])} de {miles(n)} ({pct(datos['pct_cadena'])}); las otras "
                                 f"{miles(indep)} son independientes. La cadena con más locales relevados es "
                                 f"{c1['nombre']}, con {c1['n']}."})
    m = [{"nombre": "Inicio", "ruta": "/"}, {"nombre": RAIZ_GUIAS[0], "ruta": RAIZ_GUIAS[1]}]
    ruta = RAIZ_GUIAS[1]

    def jsonld(f):
        return [
            {"@context": "https://schema.org", "@type": "CollectionPage", "name": cfg["titulo"],
             "description": cfg["descripcion"], "url": DOMINIO + ruta, "inLanguage": "es-AR", "dateModified": f,
             "isPartOf": {"@type": "WebSite", "name": "Buscafes", "url": DOMINIO + "/"},
             "hasPart": [{"@type": "WebPage", "name": p["titulo"], "url": DOMINIO + r} for r, p in con_pagina.items()]},
            jsonld_migas(m),
            {"@context": "https://schema.org", "@type": "FAQPage",
             "mainEntity": [{"@type": "Question", "name": q["pregunta"],
                             "acceptedAnswer": {"@type": "Answer", "text": q["respuesta"]}} for q in faq]},
        ]

    contexto = {
        "h1": cfg["h1"], "intro": intro, "cifras_clave": cifras_clave,
        "fecha_resenas_texto": _fecha_texto(fecha_res), "n": miles(n), "pct_esp": pct(datos["pct_esp"]),
        "barrios": [{"nombre": nb(b["nombre"]), "url": url_barrio.get(b["nombre"], ""), "n": b["n"],
                     "pct_ciudad": pct(b["n"] / n), "esp": b["esp"], "pct_esp": pct(b["pct_esp"])}
                    for b in datos["barrios"]],
        "top_esp": [{"nombre": nb(b["nombre"]), "url": url_barrio.get(b["nombre"], ""), "esp": b["esp"], "n": b["n"],
                     "pct_esp": pct(b["pct_esp"])} for b in datos["top_esp"]],
        "min_b": datos["min_b"], "n_cadena": miles(datos["n_cadena"]), "pct_cadena": pct(datos["pct_cadena"]),
        "n_indep": miles(indep), "top_cadenas": datos["top_cadenas"],
        "atributos": [dict(a, pct=pct(a["pct"]), barrio_top=nb(a["barrio_top"]) if a["barrio_top"] else "",
                           pct_barrio_top=pct(a["pct_barrio_top"])) for a in datos["atributos"]],
        "guias_categoria": [{"url": r, "texto": p.get("texto_link", p["titulo"])}
                            for r, p in con_pagina.items() if p["tipo"] == "categoria"],
        "guias_barrio": [{"url": r, "texto": p.get("texto_link", p["titulo"])}
                         for r, p in con_pagina.items() if p["tipo"] == "barrio"],
        "faq": faq,
    }
    return {"ruta": ruta, "tipo": "ciudad", "plantilla": "ciudad.html", "indexable": True,
            "titulo": cfg["titulo"], "texto_link": cfg["texto_link"], "descripcion": cfg["descripcion"],
            "migas": m, "jsonld": jsonld, "contexto": contexto, "cafes": []}
