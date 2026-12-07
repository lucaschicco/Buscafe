<!--
Texto de /como-funciona. El pipeline solo lo envuelve en la plantilla.
Si se agrega una línea que diga solo BORRADOR, la página se publica con noindex y fuera del sitemap.
Formato: párrafos separados por una línea en blanco; "## " al principio de línea = subtítulo.
Cifras vivas (se reemplazan al construir): {n_cafes}, {n_barrios}, {n_resenas}, {mediana_resenas}, {fecha_resenas}.
-->

Buscafes es un mapa independiente de cafeterías de la Ciudad de Buenos Aires con un buscador en lenguaje natural: le pedís "un café tranquilo para trabajar en Palermo" y te muestra los que mejor encajan. Las guías por tipo de café y por barrio se arman con los mismos datos. Acá contamos de dónde salen y qué límites tienen.

## De dónde salen los datos

El mapa tiene {n_cafes} cafeterías abiertas en los {n_barrios} barrios de la ciudad. La base sale de Google Maps: nombre, dirección, ubicación, horarios y reseñas públicas. Las reseñas guardadas suman {n_resenas}, procesadas hasta el {fecha_resenas}; la mitad de los cafés tiene {mediana_resenas} reseñas guardadas o más.

No publicamos el texto de las reseñas, los nombres de quienes las escribieron ni el puntaje de Google. Lo que mostramos son síntesis propias y cifras calculadas por nosotros, como "mencionado en 9 de 16 reseñas".

Solo listamos cafeterías. Cada lugar se clasifica a partir de su nombre, su descripción en Google y lo que dicen sus reseñas; bares, bodegones, restaurantes y comercios que solo venden café en grano quedan afuera de las guías.

## Cómo se generan las etiquetas

Un modelo de lenguaje lee las reseñas de cada café y propone etiquetas: productos destacados, ambiente, para qué ocasiones sirve y alertas que se repiten (por ejemplo, demoras o precios). Después, una segunda pasada cuenta en cuántas reseñas aparece cada etiqueta, si las menciones son elogios o quejas, y aplicamos reglas fijas: lo que no tiene respaldo suficiente se descarta. Preferimos quedarnos cortos antes que inventar.

Algunas reglas: un producto se marca como destacado solo si al menos 2 reseñas distintas lo elogian, y se descarta si tiene tantas quejas como elogios. Un solo comentario, por entusiasta que sea, no alcanza.

## Qué es evidencia directa

En las guías, un café entra a una categoría (por ejemplo, "cafés para trabajar") cuando al menos 2 reseñas distintas lo dicen de forma explícita, y tiene menos reseñas en contra que a favor. Por eso al lado de cada café mostramos la cifra: "en 5 de 18 reseñas".

El orden dentro de cada guía tiene en cuenta la proporción de reseñas que lo mencionan, ajustada por la cantidad de reseñas: 6 menciones sobre 23 reseñas pesan más que 2 sobre 5. En las guías de barrio, el orden sigue la valoración en Google ajustada por cantidad de reseñas, sin mostrar el puntaje.

## Cobertura y limitaciones

No todos los cafés tienen la misma cantidad de reseñas, y las reseñas no hablan de todo. Si un café no aparece en una guía, puede que cumpla la condición y simplemente no haya suficientes reseñas que lo cuenten.

Los datos se actualizan cada cierto tiempo, no en vivo. Un café que cerró hace poco puede seguir apareciendo hasta la próxima actualización; cuando un lugar deja de figurar en Google Maps, su ficha lo avisa.

Si encontrás un dato equivocado o falta tu café favorito, escribinos a buscafes.ai@gmail.com o por Instagram (@buscafes.ai).

## Independencia

Buscafes no tiene acuerdos comerciales con los cafés. Ningún café paga por aparecer ni por su posición en el mapa, en el buscador o en las guías.
