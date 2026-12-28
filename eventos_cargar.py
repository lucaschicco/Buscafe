"""Carga / lista / despublica eventos en Firestore (colección `eventos`).

Uso:
  python eventos_cargar.py eventos/duoh-2-anios.json            # modo prueba: muestra qué escribiría
  python eventos_cargar.py eventos/duoh-2-anios.json --escribir # escribe (si existía, guarda backup)
  python eventos_cargar.py --listar
  python eventos_cargar.py --despublicar <id> [--escribir]

El JSON es un objeto (o lista de objetos) con los campos que documenta eventos.py, más "id".
La web los muestra en /comunidad en hasta 10 minutos, sin deploy.
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, firestore

CRED = Path(r"C:\Users\Lucas\serviceAccountKey.json")
BACKUPS = Path(__file__).parent / "local" / "backups_eventos"
OBLIGATORIOS = ["id", "cafe_nombre", "titulo", "fecha_inicio"]


def db():
    if not firebase_admin._apps:
        # En GitHub Actions la credencial llega como secreto; en la PC se usa el archivo.
        secreto = os.environ.get("FIREBASE_SERVICE_ACCOUNT")
        cred = json.loads(secreto) if secreto else str(CRED)
        firebase_admin.initialize_app(credentials.Certificate(cred))
    return firestore.client()


def validar(e):
    falta = [k for k in OBLIGATORIOS if not e.get(k)]
    if falta:
        sys.exit(f"Faltan campos en {e.get('id', '?')}: {falta}")
    for k in ("fecha_inicio", "fecha_fin"):
        if e.get(k):
            datetime.strptime(e[k], "%Y-%m-%d")
    e.setdefault("publicado", True)


def backup(doc_id, data):
    BACKUPS.mkdir(parents=True, exist_ok=True)
    p = BACKUPS / f"{doc_id}_{datetime.now():%Y%m%d_%H%M%S}.json"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("  backup:", p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("archivo", nargs="?")
    ap.add_argument("--escribir", action="store_true")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--despublicar")
    a = ap.parse_args()
    col = db().collection("eventos")

    if a.listar:
        for d in col.stream():
            e = d.to_dict()
            print(f"{'✔' if e.get('publicado') else '✖'} {d.id:40} {e.get('fecha_inicio')}  {e.get('cafe_nombre')} — {e.get('titulo')}")
        return

    if a.despublicar:
        ref = col.document(a.despublicar)
        snap = ref.get()
        if not snap.exists:
            sys.exit("No existe " + a.despublicar)
        print("Despublicar:", a.despublicar)
        if a.escribir:
            backup(a.despublicar, snap.to_dict())
            ref.update({"publicado": False})
            print("  hecho")
        else:
            print("  (modo prueba; agregá --escribir)")
        return

    if not a.archivo:
        ap.error("falta el archivo JSON")
    datos = json.loads(Path(a.archivo).read_text(encoding="utf-8"))
    for e in datos if isinstance(datos, list) else [datos]:
        validar(e)
        doc_id = e.pop("id")
        ref = col.document(doc_id)
        snap = ref.get()
        print(f"{'ACTUALIZA' if snap.exists else 'NUEVO'} eventos/{doc_id}")
        print(json.dumps(e, ensure_ascii=False, indent=2))
        if a.escribir:
            if snap.exists:
                backup(doc_id, snap.to_dict())
            ref.set({**e, "actualizado": firestore.SERVER_TIMESTAMP})
            print("  escrito")
        else:
            print("  (modo prueba; agregá --escribir)")


if __name__ == "__main__":
    main()
