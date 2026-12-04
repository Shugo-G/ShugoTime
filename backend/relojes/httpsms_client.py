# -*- coding: utf-8 -*-
"""
Cliente httpSMS (https://httpsms.com) para el envio de notificaciones SMS.

Vendorizado desde /home/hugo/Proyectos/httpSMS/httpsms_client.py, sin la parte
de CLI/dotenv (aca la configuracion viene de settings.py / variables de entorno
del contenedor, igual que el resto de la app).
"""
import json
import logging
import time
import uuid

import requests

LOG = logging.getLogger("httpsms")

API_BASE = "https://api.httpsms.com/v1"


class HttpSMSError(Exception):
    """Error al enviar un mensaje via httpSMS."""

    def __init__(self, message, status_code=None, payload=None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class HttpSMS:
    def __init__(self, api_key, sender, timeout=15, retries=3, backoff=2.0, session=None):
        if not api_key:
            raise ValueError("Falta HTTPSMS_API_KEY.")
        if not sender:
            raise ValueError("Falta HTTPSMS_FROM.")

        self.api_key = api_key
        self.sender = sender
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff

        self.session = session or requests.Session()
        self.session.headers.update({
            "x-api-key": self.api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "shugotime-httpsms-client/1.0",
        })

    def send(self, to, content, sim=None, send_at=None, request_id=None):
        """
        Encola un SMS. Devuelve el objeto 'data' de la respuesta.

        to         -- destino en E.164, ej '+5492901222222'
        content    -- texto del mensaje
        sim        -- 'SIM1' | 'SIM2' (opcional, para telefonos dual-SIM)
        send_at    -- ISO 8601 para programarlo a futuro (hasta 480 h)
        request_id -- identificador propio para trazabilidad / idempotencia
        """
        payload = {
            "from": self.sender,
            "to": to,
            "content": content,
            "request_id": request_id or str(uuid.uuid4()),
        }
        if sim:
            payload["sim"] = sim
        if send_at:
            payload["send_at"] = send_at

        url = f"{API_BASE}/messages/send"
        last_error = None

        for attempt in range(1, self.retries + 1):
            try:
                resp = self.session.post(url, data=json.dumps(payload), timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = HttpSMSError(f"Error de red: {exc}")
                LOG.warning("httpSMS intento %s/%s fallo por red: %s", attempt, self.retries, exc)
            else:
                if 200 <= resp.status_code < 300:
                    body = resp.json()
                    data = body.get("data", {})
                    LOG.info("SMS encolado id=%s status=%s to=%s", data.get("id"), data.get("status"), to)
                    return data

                if 400 <= resp.status_code < 500:
                    raise HttpSMSError(
                        self._describe(resp),
                        status_code=resp.status_code,
                        payload=self._safe_json(resp),
                    )

                last_error = HttpSMSError(
                    self._describe(resp),
                    status_code=resp.status_code,
                    payload=self._safe_json(resp),
                )
                LOG.warning("httpSMS intento %s/%s devolvio %s", attempt, self.retries, resp.status_code)

            if attempt < self.retries:
                time.sleep(self.backoff ** attempt)

        raise last_error

    @staticmethod
    def _safe_json(resp):
        try:
            return resp.json()
        except ValueError:
            return {"raw": resp.text[:500]}

    @classmethod
    def _describe(cls, resp):
        body = cls._safe_json(resp)
        msg = body.get("message") or body.get("raw") or "sin detalle"
        detail = body.get("data")
        if isinstance(detail, dict):
            msg = f"{msg} | {detail}"
        return f"HTTP {resp.status_code}: {msg}"
