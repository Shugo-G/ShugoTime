# -*- coding: utf-8 -*-
"""
Cliente de SMSGate (SMS Gateway for Android, https://sms-gate.app) en modo
"Local server": la app corre en un celular de la red y expone una API HTTP
(por defecto en el puerto 8080) con autenticacion Basic. El SMS sale de la
linea del propio celular.

Endpoint usado: POST {url}/messages (spec en {url}/docs/swagger.json).
  - 202: mensaje encolado en el celular.
  - 409: ya existe un mensaje con ese id -> se considera ya encolado
         (pasa si se reintenta un envio cuya respuesta se perdio).
  - 400: pedido invalido (ej. numero no E.164) -> error definitivo.
  - 401/403: usuario o contrasena incorrectos -> error de configuracion.
  - sin conexion: el celular no responde (wifi caido, reiniciado, app cerrada).
  - 5xx: error transitorio, se reintenta.
"""
import logging

import requests

LOG = logging.getLogger("smsgate")


class SmsGateError(Exception):
    """Error al enviar un mensaje via SMSGate."""

    def __init__(self, message, status_code=None, sin_conexion=False):
        super().__init__(message)
        self.status_code = status_code
        self.sin_conexion = sin_conexion

    @property
    def es_configuracion(self):
        """Credenciales rechazadas: no es culpa del mensaje, conviene reintentar luego."""
        return self.status_code in (401, 403)

    @property
    def es_definitivo(self):
        """El mensaje fue rechazado (no tiene sentido reintentarlo igual)."""
        return (self.status_code is not None and 400 <= self.status_code < 500
                and not self.es_configuracion)


class SmsGate:
    def __init__(self, url, usuario, password, timeout=(5, 20), session=None):
        if not url:
            raise ValueError("Falta SMSGATE_URL.")
        if not usuario or not password:
            raise ValueError("Faltan SMSGATE_USUARIO / SMSGATE_PASSWORD.")
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.auth = (usuario, password)
        self.session.headers.update({
            "Accept": "application/json",
            "User-Agent": "shugotime-smsgate-client/1.0",
        })

    def send(self, to, texto, mensaje_id):
        """
        Encola un SMS en el celular. Devuelve {"id": ..., "state": ...}.

        to         -- destino en E.164, ej '+5492901222222'
        texto      -- texto del mensaje
        mensaje_id -- id propio (max 36 caracteres); el celular rechaza ids
                      repetidos, lo que evita SMS duplicados al reintentar
        """
        payload = {
            "id": mensaje_id,
            "textMessage": {"text": texto},
            "phoneNumbers": [to],
            "withDeliveryReport": True,
        }
        try:
            resp = self.session.post(f"{self.url}/messages", json=payload, timeout=self.timeout)
        except requests.RequestException as exc:
            # Si la respuesta se perdio pero el celular si lo encolo, el reintento
            # con el mismo id devuelve 409 y no se duplica el SMS.
            raise SmsGateError(f"Sin conexion con el celular SMSGate: {exc}", sin_conexion=True) from exc

        if resp.status_code in (200, 201, 202):
            data = self._json(resp)
            LOG.info("SMS encolado id=%s state=%s to=%s", data.get("id"), data.get("state"), to)
            return data
        if resp.status_code == 409:
            LOG.info("SMS id=%s ya estaba encolado en el celular", mensaje_id)
            return {"id": mensaje_id, "state": "duplicado"}
        raise SmsGateError(self._describir(resp), status_code=resp.status_code)

    @staticmethod
    def _json(resp):
        try:
            return resp.json()
        except ValueError:
            return {"raw": resp.text[:500]}

    @classmethod
    def _describir(cls, resp):
        body = cls._json(resp)
        msg = body.get("message") or body.get("raw") or "sin detalle"
        return f"HTTP {resp.status_code}: {msg}"
