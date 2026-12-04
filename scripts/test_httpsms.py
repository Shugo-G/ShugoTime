"""
Script de prueba para envío de SMS via httpSMS.
Uso: python test_httpsms.py <numero_destino>
     python test_httpsms.py +5492901222222
"""

import os
import sys

import requests
from dotenv import load_dotenv

# Cargar .env desde la raiz del proyecto
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

HTTPSMS_API_KEY = os.environ.get("HTTPSMS_API_KEY", "")
HTTPSMS_FROM = os.environ.get("HTTPSMS_FROM", "")
BASE_URL = "https://api.httpsms.com/v1"

HEADERS = {
    "x-api-key": HTTPSMS_API_KEY,
    "Accept": "application/json",
    "Content-Type": "application/json",
}


def verificar_config():
    print("=== Configuración ===")
    print(f"API Key : {'*' * (len(HTTPSMS_API_KEY) - 6) + HTTPSMS_API_KEY[-6:] if HTTPSMS_API_KEY else 'NO CONFIGURADA'}")
    print(f"From    : {HTTPSMS_FROM or 'NO CONFIGURADO'}")
    if not HTTPSMS_API_KEY or not HTTPSMS_FROM:
        print("\nERROR: HTTPSMS_API_KEY / HTTPSMS_FROM no están en el .env")
        sys.exit(1)


def enviar_mensaje(to):
    mensaje = "DPOSS: mensaje de prueba de la integración httpSMS."
    print("\n=== Enviando SMS de prueba ===")
    print(f"Destino : {to}")
    print(f"From    : {HTTPSMS_FROM}")
    print(f"Mensaje : {mensaje}\n")

    resp = requests.post(
        f"{BASE_URL}/messages/send",
        json={"from": HTTPSMS_FROM, "to": to, "content": mensaje},
        headers=HEADERS,
        timeout=15,
    )
    print(f"HTTP {resp.status_code}")
    try:
        print(resp.json())
    except Exception:
        print(resp.text)

    if resp.ok:
        print("\n✅ SMS encolado correctamente.")
    else:
        print("\n❌ Error al enviar el mensaje.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python test_httpsms.py <numero_destino>")
        print("     Ejemplo: python test_httpsms.py +5492901222222")
        sys.exit(1)

    verificar_config()
    enviar_mensaje(sys.argv[1])
