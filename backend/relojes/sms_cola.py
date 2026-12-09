# -*- coding: utf-8 -*-
"""
Cola persistente de notificaciones SMS (httpSMS) por fichada.

1. El ciclo de lectura, al insertar fichadas nuevas, llama a `encolar()`:
   crea una NotificacionSms "pendiente" por fichada, sin llamadas externas
   (solo SQLite), asi no demora la lectura ni depende de la red.
2. Un trabajo de APScheduler (ver scheduler.py) ejecuta `procesar_pendientes()`
   cada SMS_COLA_INTERVALO_SEG segundos, y tambien apenas termina de encolarse
   un lote (`disparar()`). Resuelve el celular de cada agente en persons_data
   y envia el SMS, dejando el resultado en la misma fila:
     - enviado  -> httpSMS acepto el mensaje (queda mensaje_id)
     - omitido  -> no correspondia enviar (sin persons_data, notif_cel off)
     - error    -> correspondia enviar pero no se pudo (sin celular, celular
                   no interpretable, rechazo de la API, reintentos agotados)
   Si falla la base de personal o falta la configuracion de httpSMS, la fila
   sigue "pendiente" sin limite y se envia cuando se resuelva. Los errores de
   red / 5xx se reintentan hasta SMS_MAX_INTENTOS. Como las pendientes viven
   en la base, sobreviven a un reinicio del contenedor.

   No hay limite de antiguedad: las fichadas de un reloj que estuvo un tiempo
   desconectado se notifican igual al insertarse (le sirven al agente como
   constancia de que la fichada quedo registrada).
"""
import logging
import threading
from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from .db import conectar_personal
from .httpsms_client import HttpSMS, HttpSMSError

logger = logging.getLogger(__name__)

# Evita que dos ejecuciones procesen la cola a la vez (job periodico + disparo)
_lock = threading.Lock()

_LOTE = 200


def _aware(ts):
    if ts is not None and timezone.is_naive(ts):
        return timezone.make_aware(ts)
    return ts


def encolar(notif_data, ciclo, nombre_reloj):
    """
    Crea una NotificacionSms por fichada nueva.
    notif_data: list de (idper_str, timestamp, tipo_label)
    """
    from .models import NotificacionSms

    ahora = timezone.now()
    filas = [
        NotificacionSms(
            ciclo=ciclo, reloj_nombre=nombre_reloj, idper=idper,
            tipo_fichada=tipo, fichada_hora=_aware(ts), timestamp=ahora,
            estado=NotificacionSms.ESTADO_PENDIENTE,
        )
        for idper, ts, tipo in notif_data
    ]
    NotificacionSms.objects.bulk_create(filas)
    return len(filas)


def disparar():
    """Pide al scheduler procesar la cola ya mismo (sin esperar el intervalo)."""
    try:
        from . import scheduler
        scheduler.procesar_cola_sms_ahora()
    except Exception as e:  # el job periodico la va a procesar igual
        logger.warning("No se pudo disparar el procesamiento de la cola SMS: %s", e)


def _datos_agentes(idpers):
    """{idper_zfill11: {"notif_cel", "celular", "nombre"}} para los legajos dados."""
    from .zk_reader import COL_IDPER

    sin_ceros = sorted({i.lstrip("0") or "0" for i in idpers} | set(idpers))
    pg = conectar_personal()
    try:
        with pg, pg.cursor() as cur:
            # Si un legajo tiene mas de una fila en persons_data, la mas reciente
            cur.execute(
                "SELECT DISTINCT ON (TRIM(pd.idper)) pd.idper, pd.notif_cel, pd.telefonos, "
                "TRIM(COALESCE(p.nombre,'') || ' ' || COALESCE(p.apellido,'')) "
                "FROM public.persons_data pd "
                "LEFT JOIN public.persons p ON p.idper = pd.idper "
                "WHERE TRIM(pd.idper) = ANY(%s) "
                "ORDER BY TRIM(pd.idper), pd.updated DESC NULLS LAST",
                [sin_ceros],
            )
            rows = cur.fetchall()
    finally:
        pg.close()

    info = {}
    for idper, notif_cel, celular, nombre in rows:
        info[str(idper).strip().zfill(COL_IDPER)] = {
            "notif_cel": bool(notif_cel),
            "celular": celular,
            "nombre": (nombre or "").strip(),
        }
    return info


def procesar_pendientes():
    """Envia las notificaciones pendientes. Devuelve la cantidad procesada."""
    if not _lock.acquire(blocking=False):
        return 0
    close_old_connections()
    try:
        return _procesar()
    except Exception:
        logger.exception("Error procesando la cola de SMS")
        return 0
    finally:
        close_old_connections()
        _lock.release()


def _procesar():
    from .models import NotificacionSms
    from .zk_reader import normalizar_telefono

    vigentes = pendientes = list(
        NotificacionSms.objects.filter(estado=NotificacionSms.ESTADO_PENDIENTE).order_by("id")[:_LOTE]
    )
    if not pendientes:
        return 0

    api_key = settings.HTTPSMS_API_KEY
    remitente = settings.HTTPSMS_FROM
    if not api_key or not remitente:
        # Quedan pendientes: se envian cuando se corrija la configuracion
        logger.warning("HTTPSMS_API_KEY/HTTPSMS_FROM no configurados: %d SMS pendientes", len(vigentes))
        _marcar_reintento(vigentes, "HTTPSMS_API_KEY/HTTPSMS_FROM no configurados")
        return len(pendientes)

    try:
        info_por_idper = _datos_agentes([n.idper for n in vigentes])
    except Exception as e:
        logger.warning("Cola SMS: error consultando persons_data: %s", e)
        _marcar_reintento(vigentes, f"Error consultando persons_data: {e}")
        return len(pendientes)

    # Un solo intento por vuelta: si falla por red/5xx se reintenta en la proxima
    cliente = HttpSMS(api_key=api_key, sender=remitente, retries=1)
    max_intentos = settings.SMS_MAX_INTENTOS

    for n in vigentes:
        info = info_por_idper.get(n.idper)
        if info is None:
            _cerrar(n, NotificacionSms.ESTADO_OMITIDO, "El legajo no tiene registro en persons_data")
            continue
        n.nombre = info["nombre"]
        if not info["notif_cel"]:
            _cerrar(n, NotificacionSms.ESTADO_OMITIDO,
                    "Notificaciones por SMS desactivadas para este agente (notif_cel)")
            continue
        if not info["celular"]:
            _cerrar(n, NotificacionSms.ESTADO_ERROR, "El agente no tiene celular cargado (persons_data.telefonos)")
            continue
        to = normalizar_telefono(info["celular"])
        if not to:
            _cerrar(n, NotificacionSms.ESTADO_ERROR, f"Teléfono sin formato +549XXXXXXXXXX: {info['celular']!r}")
            continue

        n.telefono = to
        hora = timezone.localtime(n.fichada_hora).strftime("%d/%m/%Y %H:%M:%S") if n.fichada_hora else "—"
        n.mensaje = f"DPOSS: fichada registrada. Tipo: {n.tipo_fichada}. Hora: {hora}."
        n.intentos += 1
        try:
            # request_id = id de la fila: si se reintenta, httpSMS puede reconocer el duplicado
            data = cliente.send(to, n.mensaje, request_id=f"shugotime-sms-{n.id}")
        except HttpSMSError as e:
            definitivo = e.status_code is not None and 400 <= e.status_code < 500
            if definitivo or n.intentos >= max_intentos:
                _cerrar(n, NotificacionSms.ESTADO_ERROR,
                        str(e) if definitivo else f"Reintentos agotados ({n.intentos}): {e}")
            else:
                n.detalle = str(e)
                n.save(update_fields=["nombre", "telefono", "mensaje", "intentos", "detalle"])
            continue
        except Exception as e:
            n.detalle = str(e)
            if n.intentos >= max_intentos:
                _cerrar(n, NotificacionSms.ESTADO_ERROR, f"Reintentos agotados ({n.intentos}): {e}")
            else:
                n.save(update_fields=["nombre", "telefono", "mensaje", "intentos", "detalle"])
            continue

        n.mensaje_id = str(data.get("id") or "")
        _cerrar(n, NotificacionSms.ESTADO_ENVIADO, f"id={n.mensaje_id}")

    return len(pendientes)


def _cerrar(n, estado, detalle):
    n.estado = estado
    n.detalle = detalle
    n.save(update_fields=["estado", "detalle", "nombre", "telefono", "mensaje", "intentos", "mensaje_id"])


def _marcar_reintento(notifs, detalle):
    from .models import NotificacionSms
    NotificacionSms.objects.filter(id__in=[n.id for n in notifs]).update(detalle=detalle)
