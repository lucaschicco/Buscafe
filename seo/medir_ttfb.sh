#!/usr/bin/env bash
# Mide el TTFB de las rutas SEO desde esta máquina (sección 8 del brief).
#   bash seo/medir_ttfb.sh                       # contra https://buscafes.com.ar
#   bash seo/medir_ttfb.sh http://127.0.0.1:8077 # contra la app local
# Cada ruta se pide 3 veces: la primera puede incluir el arranque en frío de App Service.
BASE="${1:-https://buscafes.com.ar}"
RUTAS=(/ /como-funciona /robots.txt /sitemap.xml /llms.txt /cafes/japoneses /cafes/para-trabajar /barrio/belgrano)
printf "%-24s %6s %9s %9s %9s\n" ruta status ttfb_1 ttfb_2 ttfb_3
for r in "${RUTAS[@]}"; do
  linea=$(printf "%-24s" "$r")
  for i in 1 2 3; do
    out=$(curl -s -o /dev/null -w "%{http_code} %{time_starttransfer}" -A "buscafes-ttfb/1.0" "$BASE$r")
    [ "$i" = 1 ] && linea="$linea $(printf "%6s" "${out% *}")"
    linea="$linea $(printf "%8.3fs" "${out#* }")"
  done
  echo "$linea"
done
