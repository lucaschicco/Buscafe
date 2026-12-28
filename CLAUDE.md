# Buscafes

Mapa de cafeterías de Buenos Aires (buscafes.com.ar). Hablale a Lucas en español rioplatense, con textos cortos y simples.
Este repo es público: no subas credenciales, planillas ni documentos internos.

Un push a `main` publica. Antes de mergear o pushear a `main`, mostrale a Lucas el contenido y esperá su OK.

## Publicar un evento (sirve desde una sesión en la nube)
1. Creá `eventos/publicar/<id>.json` con un objeto:
   `{"id": "<cafe>-<evento>-AAAA-MM-DD", "cafe_id": "<place_id>", "cafe_nombre": "", "barrio": "", "direccion": "calle y número", "titulo": "corto", "descripcion": "1 o 2 frases propias, sin copiar el posteo", "fecha_inicio": "AAAA-MM-DD", "fecha_fin": "AAAA-MM-DD", "horario": "16 a 20 hs", "link": "https://www.instagram.com/p/.../", "fuente": "instagram", "publicado": true}`
   - `cafe_id`, `barrio` y nombre salen de https://jsonbuscafe.blob.core.windows.net/contbuscafe/geojson_data_latest.json (properties `id`, `Nombre`, `Barrio`; viene en gzip). Si no lo podés bajar, dejá `cafe_id` vacío: el evento se publica igual, sin el botón "Ver en el mapa".
   - Si un café tiene varios locales, elegí el de la dirección del posteo. No inventes datos que falten: preguntale a Lucas.
2. Al llegar a `main`, la acción "Publicar eventos" lo escribe en Firestore. Se ve en /comunidad en hasta 10 minutos, sin deploy.
3. La misma acción deja las stories de Instagram en la rama `stories`: `<id>_manana.png` y `<id>_hoy.png`, más `<id>_proximos.png` si faltan 2 días o más. Traelas y mandáselas a Lucas.
4. Para corregir un evento, editá su archivo. Para bajarlo, poné `"publicado": false` (borrar el archivo no lo baja).

## Sumar una novedad a la campanita
Agregá una entrada arriba de todo en `novedades.json`, con un `id` nuevo y los campos de las que ya están. Al llegar a `main` se despliega el sitio.
