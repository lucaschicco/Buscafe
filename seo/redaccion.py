# -*- coding: utf-8 -*-
"""
Redacción con LLM de los textos de las páginas SEO (párrafos por café y síntesis de fichas).

Reglas: el LLM solo ve las reseñas relevantes y las cifras ya calculadas en Python; no inventa,
no cita textual y no pone números propios. Cada salida se valida en código:
  - ninguna secuencia de 7+ palabras copiada de una reseña
  - todo número del texto tiene que estar entre las cifras que se le pasaron
Si falla, se reintenta una vez con el error; si vuelve a fallar, el texto queda vacío y va al reporte.

Cache por hash de la entrada (local/seo/redaccion_cache.json): sin cambios en las reseñas o las
cifras, no se vuelve a llamar a la API.

Modos (Redactor(modo=...)):
  "placeholder" -> no llama a la API: textos de relleno, para revisar estructura
  "estimar"     -> solo cuenta tokens (count_tokens no se cobra)
  "real"        -> llama a la API, con tope de gasto
"""
import hashlib
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from datos_seo import SALIDA, norm

MODELO = "claude-sonnet-5-5"
EFFORT = "low"
MAX_TOKENS = 3000
PRECIO = (2.00, 10.00)     # USD por millón (input, output), sincrónico
SALIDA_SUPUESTA = {"categoria": 350, "barrio": 250, "ficha": 700}
PATH_CACHE = SALIDA / "redaccion_cache.json"
MAX_RESEÑAS = {"categoria": 12, "barrio": 10, "ficha": 28}
NGRAMA_COPIA = 7

SYSTEM = """Escribís textos para buscafes.com.ar, una guía independiente de cafés de Buenos Aires.
Te paso reseñas públicas de un café y cifras ya calculadas. Reglas, sin excepción:
- Escribí en español rioplatense neutro, en tercera persona, con tus palabras. Tono informativo, sin marketing.
- Usá SOLO lo que dicen las reseñas que te paso. Si algo no está, no lo pongas. No inventes productos,
  precios, horarios ni datos del lugar.
- No cites textual: nunca copies más de 4 palabras seguidas de una reseña. No uses comillas.
- No menciones a quienes escribieron las reseñas, ni estrellas, ni ratings, ni "Google".
- Números: solo podés usar las cifras que te paso, con la forma "en X de N reseñas". Ningún otro número
  (ni precios, ni años, ni cantidades).
- Afirmá solo lo que se repite en al menos 2 reseñas. Lo que dice una sola reseña no va, y nunca
  una acusación de una sola reseña (cobros, higiene, maltrato).
- Quejas: solo las que se repiten en 2 o más reseñas, con el mismo peso que los elogios. Si no hay
  quejas que se repitan, no hables de quejas (ni digas que no las hay).
- No escribas sobre lo que no aparece en las reseñas ("no se mencionan...", "no hay quejas...").
- Respetá el largo máximo que se pide.
- Nada de superlativos absolutos ("el mejor de Buenos Aires", "imperdible").
Respondé SOLO con el JSON pedido, sin texto alrededor."""

PEDIDOS = {
    "categoria": ('Escribí un párrafo de 50 a 85 palabras sobre {nombre} en relación con: {atributo}. '
                  'Usá la cifra principal. Respondé {{"parrafo": "..."}}'),
    "barrio": ('Escribí 1 o 2 oraciones (25 a 45 palabras) que digan qué distingue a {nombre} según sus reseñas. '
               'Respondé {{"parrafo": "..."}}'),
    "ficha": ('Escribí la síntesis de las reseñas de {nombre} en tres partes, de 1 a 3 oraciones y hasta 55 '
              'palabras cada una: qué destaca, para qué ocasión sirve y alertas recurrentes (si no hay quejas que '
              'se repitan en 2 o más reseñas, dejá "alertas" vacío). '
              'Respondé {{"destaca": "...", "ocasion": "...", "alertas": "..."}}'),
}
MAX_PALABRAS = {"categoria": 95, "barrio": 50, "ficha": 65}   # por campo; margen sobre lo pedido


class Redactor:
    def __init__(self, modo="placeholder", max_usd=3.0):
        self.modo, self.max_usd = modo, max_usd
        self.cache = json.loads(PATH_CACHE.read_text(encoding="utf-8")) if PATH_CACHE.exists() else {}
        self.gastado, self.tokens_in, self.salida_est, self.llamadas = 0.0, 0, 0, 0
        self.fallidos = []          # (clave, tipo, nombre, motivo)
        self.pendientes = []        # trabajos encolados para ejecutar en paralelo
        self._lock = threading.Lock()
        self._cliente = None

    # ---------------------------------------------------------------- interfaz
    def pedir(self, tipo, cafe, reseñas, cifras, atributo=""):
        """Encola un texto. Devuelve la clave para leerlo con texto(clave) después de ejecutar()."""
        reseñas = reseñas[:MAX_RESEÑAS[tipo]]
        cif = "\n".join(f"- {k}: {v}" for k, v in cifras.items()) or "(sin cifras)"
        user = (f"Café: {cafe['nombre']} ({cafe.get('barrio')})\n"
                f"{PEDIDOS[tipo].format(nombre=cafe['nombre'], atributo=atributo)}\n\n"
                f"Cifras que podés usar:\n{cif}\n\nReseñas ({len(reseñas)}):\n"
                + "\n".join(f"{i}. {r[:900]}" for i, r in enumerate(reseñas, 1)))
        clave = hashlib.sha1(f"{MODELO}|{tipo}|{SYSTEM}|{user}".encode("utf-8")).hexdigest()
        permitidos = {str(n) for v in cifras.values() for n in re.findall(r"\d+", str(v))}
        self.pendientes.append((clave, tipo, cafe["nombre"], user, reseñas, permitidos))
        return clave

    def ejecutar(self, hilos=4, limite=None):
        """limite: modo prueba, redacta solo N textos nuevos repartidos entre los tipos."""
        trabajos = [t for t in self.pendientes if t[0] not in self.cache]
        self.pendientes = []
        if limite:
            por_tipo = {}
            for t in trabajos:
                por_tipo.setdefault(t[1], []).append(t)
            elegidos = []
            while len(elegidos) < limite and any(por_tipo.values()):
                for lista in por_tipo.values():
                    if lista and len(elegidos) < limite:
                        elegidos.append(lista.pop(0))
            trabajos = elegidos
        self.probados = [t[0] for t in trabajos]
        if self.modo == "estimar":
            for t in trabajos:
                self._estimar(t)
            return
        if self.modo == "placeholder":
            return
        with ThreadPoolExecutor(hilos) as ex:
            list(ex.map(self._redactar, trabajos))
        self._guardar()

    def texto(self, clave, tipo):
        if clave in self.cache:
            return self.cache[clave]["salida"]
        if self.modo == "placeholder":
            return {"parrafo": "[párrafo pendiente de redacción]"} if tipo != "ficha" else \
                {"destaca": "[síntesis pendiente]", "ocasion": "[síntesis pendiente]", "alertas": ""}
        return {} if tipo == "ficha" else {"parrafo": ""}

    def resumen(self):
        if self.modo == "estimar":
            usd = (self.tokens_in * PRECIO[0] + self.salida_est * PRECIO[1]) / 1e6
            return (f"{self.llamadas} textos nuevos (sin cache) | input {self.tokens_in:,} tok | "
                    f"salida supuesta {self.salida_est:,} tok | ~USD {usd:.2f} sincrónico")
        return f"{self.llamadas} llamadas | USD {self.gastado:.3f} | {len(self.fallidos)} textos inválidos"

    # ---------------------------------------------------------------- internos
    def cliente(self):
        if self._cliente is None:
            import anthropic
            from clasificar_establecimientos import api_key
            self._cliente = anthropic.Anthropic(api_key=api_key(), max_retries=4)
        return self._cliente

    def _estimar(self, t):
        clave, tipo, nombre, user, *_ = t
        n = self.cliente().messages.count_tokens(model=MODELO, system=SYSTEM,
                                                 messages=[{"role": "user", "content": user}]).input_tokens
        self.tokens_in += n
        self.salida_est += SALIDA_SUPUESTA[tipo]
        self.llamadas += 1

    def _llamar(self, mensajes):
        r = self.cliente().messages.create(model=MODELO, max_tokens=MAX_TOKENS, system=SYSTEM,
                                           output_config={"effort": EFFORT}, messages=mensajes)
        u = r.usage
        with self._lock:
            self.gastado += (u.input_tokens * PRECIO[0] + u.output_tokens * PRECIO[1]) / 1e6
            self.llamadas += 1
        texto = "".join(b.text for b in r.content if b.type == "text").strip()
        return re.sub(r"^```(json)?|```$", "", texto).strip()

    def _redactar(self, t):
        clave, tipo, nombre, user, reseñas, permitidos = t
        with self._lock:
            if self.gastado >= self.max_usd:
                self.fallidos.append((clave, tipo, nombre, f"tope de gasto USD {self.max_usd}"))
                return
        mensajes = [{"role": "user", "content": user}]
        motivo = ""
        for intento in range(2):
            try:
                crudo = self._llamar(mensajes)
                salida = json.loads(crudo)
                motivo = validar(salida, reseñas, permitidos, MAX_PALABRAS[tipo])
            except (json.JSONDecodeError, ValueError) as e:
                crudo, salida, motivo = locals().get("crudo", ""), None, f"JSON inválido: {e}"
            except Exception as e:   # error de API: no reintentar con feedback
                motivo = f"API: {str(e)[:200]}"
                break
            if not motivo:
                with self._lock:
                    self.cache[clave] = {"tipo": tipo, "nombre": nombre, "salida": salida}
                return
            mensajes = mensajes + [{"role": "assistant", "content": crudo},
                                   {"role": "user", "content": f"No cumple las reglas: {motivo}. Corregilo y "
                                                               f"respondé de nuevo solo con el JSON."}]
        with self._lock:
            self.fallidos.append((clave, tipo, nombre, motivo))

    def _guardar(self):
        PATH_CACHE.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1), encoding="utf-8")


def validar(salida, reseñas, permitidos, max_palabras=None):
    if not isinstance(salida, dict):
        return "la respuesta no es un objeto JSON"
    textos = [str(v) for v in salida.values() if v]
    if not textos:
        return "texto vacío"
    palabras_res = [re.findall(r"[a-z0-9]+", norm(r)) for r in reseñas]
    ngramas = {" ".join(p[i:i + NGRAMA_COPIA]) for p in palabras_res for i in range(len(p) - NGRAMA_COPIA + 1)}
    for t in textos:
        w = re.findall(r"[a-z0-9]+", norm(t))
        for i in range(len(w) - NGRAMA_COPIA + 1):
            if " ".join(w[i:i + NGRAMA_COPIA]) in ngramas:
                return f"copia textual de una reseña ({' '.join(w[i:i + NGRAMA_COPIA])})"
        extra = set(re.findall(r"\d+", t)) - permitidos
        if extra:
            return f"usa números que no están en las cifras: {sorted(extra)}"
        if '"' in t or "“" in t or "«" in t:
            return "usa comillas"
        if max_palabras and len(t.split()) > max_palabras:
            return f"es demasiado largo ({len(t.split())} palabras; máximo {max_palabras} por campo)"
    return ""
