# -*- coding: utf-8 -*-
"""
Modulo de lectura de relojes ZK.
Adaptado de leer_relojes.py para funcionar con modelos Django y
registrar logs en la base de datos en lugar de imprimir en consola.
"""
import os
import re
import threading
from datetime import datetime

import psycopg2
import requests
from django.conf import settings
from django.utils import timezone

from zk import ZK

from . import sms_cola


# Mapeo de tipo de fichada ZK -> idtctrlper de base de datos
PUNCH_MAP = {
    0: 1,   # Check In      -> Entrada
    1: 2,   # Check Out     -> Salida
    4: 3,   # Overtime In   -> Almuerzo
    5: 4,   # Overtime Out  -> Regreso Almuerzo
}

COL_IDPER      = 11
COL_HORA       = 23
COL_IDADM      = 6
COL_IDTCTRLPER = 12
COL_IP         = 24
COL_NOMBRE     = 30


def punch_to_idtctrlper(punch):
    return PUNCH_MAP.get(punch, 99)


def _log(ciclo, nombre, operacion, detalle, advertencia=False):
    """Crea un LogEntry en la base de datos."""
    from .models import LogEntry
    LogEntry.objects.create(
        ciclo=ciclo,
        reloj_nombre=nombre,
        operacion=operacion,
        detalle=detalle,
        advertencia=advertencia,
        timestamp=timezone.now(),
    )


def _guardar_fichadas(attendances, idadm, ip_reloj, nombre_reloj, usuarios=None):
    """Guarda las fichadas en un archivo de texto (backup local).

    usuarios: dict {user_id_str: nombre} obtenido de conn.get_users().
              Si se provee, se agrega el nombre de cada usuario al final de la línea.
    """
    fichadas_dir = settings.FICHADAS_DIR
    os.makedirs(fichadas_dir, exist_ok=True)
    filepath = os.path.join(fichadas_dir, f"{nombre_reloj}.txt")
    ordenadas = sorted(attendances, key=lambda a: a.timestamp, reverse=True)

    contenido_existente = ""
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            contenido_existente = f.read()

    nuevas_lineas = (
        f"# Lectura: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        f" - {len(ordenadas)} fichadas\n"
    )
    for a in ordenadas:
        idper      = str(a.user_id).zfill(COL_IDPER)
        hora       = a.timestamp.strftime("%Y-%m-%d %H:%M:%S.000")
        idtctrlper = punch_to_idtctrlper(a.punch)
        nombre_usuario = (usuarios or {}).get(str(a.user_id), "")
        nuevas_lineas += (
            f"{idper:<{COL_IDPER}} "
            f"{hora:<{COL_HORA}} "
            f"{idadm:<{COL_IDADM}} "
            f"{idtctrlper:<{COL_IDTCTRLPER}} "
            f"{ip_reloj:<{COL_IP}} "
            f"{nombre_usuario:<{COL_NOMBRE}}\n"
        )

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(nuevas_lineas + contenido_existente)
    return filepath


TIPO_LABELS = {1: "Entrada", 2: "Salida", 3: "Almuerzo", 4: "Regreso Almuerzo"}

_wasapi_from_id_cache = None


def _wasapi_from_id():
    """Devuelve el from_id configurado, o lo auto-descubre de /whatsapp-numbers."""
    global _wasapi_from_id_cache
    if _wasapi_from_id_cache:
        return _wasapi_from_id_cache
    from_id_env = getattr(settings, "WASAPI_FROM_ID", "")
    if from_id_env:
        _wasapi_from_id_cache = int(from_id_env)
        return _wasapi_from_id_cache
    try:
        api_key = settings.WASAPI_API_KEY
        resp = requests.get(
            "https://api-ws.wasapi.io/api/v1/whatsapp-numbers",
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=10,
        )
        data = resp.json()
        numeros = data.get("results") or data if isinstance(data, list) else []
        if numeros:
            _wasapi_from_id_cache = int(numeros[0]["id"])
            return _wasapi_from_id_cache
    except Exception:
        pass
    return None


def _notificar_fichadas(notif_data, ciclo, nombre_reloj):
    """
    Envía notificaciones WhatsApp por cada fichada nueva.
    notif_data: list de (idper_str, timestamp, tipo_label)
    Se ejecuta en hilo separado.
    """
    api_key = getattr(settings, "WASAPI_API_KEY", "")
    if not api_key:
        _log(ciclo, nombre_reloj, "WhatsApp", "WASAPI_API_KEY no configurada, notificaciones desactivadas", advertencia=True)
        return

    from_id = _wasapi_from_id()
    if not from_id:
        _log(ciclo, nombre_reloj, "WhatsApp", "from_id no disponible, notificaciones omitidas", advertencia=True)
        return

    # Consultar teléfonos habilitados en persons_data
    db_conf = settings.FICHADAS_DB
    try:
        conn = psycopg2.connect(
            host=db_conf["host"], port=db_conf["port"], dbname=db_conf["dbname"],
            user=db_conf["user"], password=db_conf["password"],
            options=db_conf.get("options", ""),
        )
        with conn.cursor() as cur:
            cur.execute("SELECT idper, celular FROM persons_data WHERE notif_cel = true AND celular IS NOT NULL AND celular <> ''")
            rows = cur.fetchall()
        conn.close()
    except Exception as e:
        _log(ciclo, nombre_reloj, "WhatsApp", f"Error consultando persons_data: {e}", advertencia=True)
        return

    # Normalizar idper a formato zero-padded para comparar
    telefonos = {}
    for row in rows:
        idper_norm = str(row[0]).strip().zfill(COL_IDPER)
        celular = ''.join(filter(str.isdigit, str(row[1]).strip()))
        if celular:
            telefonos[idper_norm] = celular

    candidatos = [(idper, ts, tipo) for idper, ts, tipo in notif_data if idper in telefonos]
    _log(ciclo, nombre_reloj, "WhatsApp",
         f"{len(telefonos)} contactos con notif_cel activo, {len(candidatos)} fichadas a notificar")

    if not candidatos:
        return

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }

    enviados = errores = 0
    for idper, timestamp, tipo in candidatos:
        wa_id = telefonos[idper]
        hora_str = timestamp.strftime("%d/%m/%Y %H:%M:%S")
        mensaje = f"Se registró tu fichada:\n\nTipo: {tipo}\nHora: {hora_str}"
        try:
            resp = requests.post(
                "https://api-ws.wasapi.io/api/v1/whatsapp-messages",
                json={"message": mensaje, "wa_id": wa_id, "from_id": from_id},
                headers=headers,
                timeout=10,
            )
            if resp.ok:
                enviados += 1
                _log(ciclo, nombre_reloj, "WhatsApp", f"OK → idper {idper} ({tipo})")
            else:
                errores += 1
                _log(ciclo, nombre_reloj, "WhatsApp",
                     f"Error → idper {idper}: HTTP {resp.status_code} - {resp.text[:150]}",
                     advertencia=True)
        except Exception as e:
            errores += 1
            _log(ciclo, nombre_reloj, "WhatsApp", f"Error → idper {idper}: {e}", advertencia=True)

    _log(ciclo, nombre_reloj, "WhatsApp", f"Resultado: {enviados} enviados, {errores} errores")


# Area de telefono a usar cuando el numero cargado no trae codigo de area
# (la gran mayoria del personal es de Ushuaia).
_DEFAULT_AREA_CODE = "2901"

_SEPARADORES_MULTIPLES = re.compile(r"[/,;\n]|\by\b|\bo\b", re.IGNORECASE)
_NO_DIGITO = re.compile(r"\D")
_GRUPOS = re.compile(r"[\s\-\(\)\.]+")


def normalizar_telefono(raw):
    """
    Normaliza un numero de celular argentino (cargado en persons_data.celular
    con formatos muy inconsistentes) a E.164 (+549...) para httpSMS.

    Si la celda tiene mas de un numero (separados por '/', ',', ';', etc.)
    se queda solo con el primero.

    Devuelve el numero normalizado, o None si no se puede interpretar con
    confianza (en ese caso se omite la notificacion en vez de arriesgar un
    numero mal armado).
    """
    if not raw:
        return None
    raw = str(raw).strip()
    if not raw:
        return None

    primero = _SEPARADORES_MULTIPLES.split(raw)[0].strip()
    if not primero:
        return None

    # Ya viene en formato internacional: "+54 9 2901 60-4590"
    if primero.startswith("+54"):
        resto = _NO_DIGITO.sub("", primero)[2:]
        if not resto:
            return None
        if not resto.startswith("9"):
            resto = "9" + resto
        return f"+54{resto}"

    # Grupos separados por espacios/guiones/parentesis/puntos: permiten
    # distinguir codigo de area de numero local cuando el formato original
    # ya los separa (ej "351-2515481", "(2901) 15 - 491354.", "15-506795").
    grupos = [g for g in _GRUPOS.split(primero) if g]
    grupos_digitos = [_NO_DIGITO.sub("", g) for g in grupos]
    grupos_digitos = [g for g in grupos_digitos if g]

    area = local = None

    if len(grupos_digitos) >= 2:
        primer_grupo = grupos_digitos[0]
        if primer_grupo.startswith("0") and len(primer_grupo) > 1:
            primer_grupo = primer_grupo[1:]

        if primer_grupo == "15":
            # marca de celular sin codigo de area explicito
            area = _DEFAULT_AREA_CODE
            local = "".join(grupos_digitos[1:])
        elif grupos_digitos[1] == "15":
            # codigo de area + marca de celular + numero local
            area = primer_grupo
            local = "".join(grupos_digitos[2:])
        elif len(primer_grupo) in (2, 3, 4) and len("".join(grupos_digitos[1:])) in (6, 7, 8):
            area = primer_grupo
            local = "".join(grupos_digitos[1:])

    if area and local:
        return f"+549{area}{local}"

    # Un unico bloque de digitos, sin separadores utiles
    digitos = _NO_DIGITO.sub("", primero)
    if not digitos:
        return None

    if digitos.startswith("15") and len(digitos) in (8, 9):
        return f"+549{_DEFAULT_AREA_CODE}{digitos[2:]}"

    if digitos.startswith(_DEFAULT_AREA_CODE) and len(digitos) == 10:
        return f"+549{digitos}"

    if len(digitos) in (6, 7):
        return f"+549{_DEFAULT_AREA_CODE}{digitos}"

    # Codigo de area de otra provincia sin separadores (ej "2644867351"):
    # no hay forma confiable de saber donde corta sin un mal formato -> se omite.
    return None


def _insertar_fichadas(attendances, idadm, ip_reloj, ciclo, nombre, notificar_sms=True):
    """Inserta las fichadas en la base de datos de personal via psycopg2.

    notificar_sms: si es False (reloj sin notificaciones habilitadas) no se
    envian SMS ni se registra NotificacionSms por estas fichadas.
    """
    SQL = """
        INSERT INTO public.ingresopersonal (idper, hora, idadm, idtctrlper, ip)
        VALUES (%s, %s, %s, %s, %s)
    """
    registros = [
        (
            str(a.user_id).zfill(COL_IDPER),
            a.timestamp,
            idadm,
            punch_to_idtctrlper(a.punch),
            ip_reloj,
        )
        for a in attendances
    ]
    db_conf = settings.FICHADAS_DB
    conn = psycopg2.connect(
        host=db_conf["host"],
        port=db_conf["port"],
        dbname=db_conf["dbname"],
        user=db_conf["user"],
        password=db_conf["password"],
        options=db_conf.get("options", ""),
    )
    try:
        with conn:
            with conn.cursor() as cur:
                cur.executemany(SQL, registros)
        _log(ciclo, nombre, "Base de datos", f"Insertados {len(registros)} registros OK")
    finally:
        conn.close()

    if not notificar_sms:
        _log(ciclo, nombre, "SMS", "Notificaciones SMS deshabilitadas para este reloj, no se envian")
        return

    # Notificaciones SMS: se encolan como "pendientes" (solo SQLite, no bloquea
    # el ciclo) y las envia el trabajo periodico de sms_cola.
    notif_data = [
        (
            str(a.user_id).zfill(COL_IDPER),
            a.timestamp,
            TIPO_LABELS.get(punch_to_idtctrlper(a.punch), "Desconocido"),
        )
        for a in attendances
    ]
    try:
        encoladas = sms_cola.encolar(notif_data, ciclo, nombre)
        _log(ciclo, nombre, "SMS", f"{encoladas} notificaciones SMS encoladas")
        sms_cola.disparar()
    except Exception as e:
        _log(ciclo, nombre, "SMS", f"Error encolando notificaciones SMS: {e}", advertencia=True)


def _filtrar_nuevas_fichadas(attendances, ciclo, nombre):
    """
    Devuelve solo las fichadas genuinamente nuevas:
    1. Elimina dobles fichadas: registros consecutivos del mismo usuario en menos de 60 s (conserva el primero).
    2. Elimina registros ya presentes en la DB (por idper + hora, independiente de la IP del reloj).
    """
    if not attendances:
        return []

    # Paso 1: eliminar dobles fichadas por usuario
    ordenadas = sorted(attendances, key=lambda a: (str(a.user_id), a.timestamp))
    sin_dobles = []
    ultima_ts = {}
    for a in ordenadas:
        uid = str(a.user_id)
        prev = ultima_ts.get(uid)
        if prev is not None and (a.timestamp - prev).total_seconds() < 60:
            continue
        ultima_ts[uid] = a.timestamp
        sin_dobles.append(a)

    omitidas_dobles = len(attendances) - len(sin_dobles)
    if omitidas_dobles:
        _log(ciclo, nombre, "Dedup",
             f"Omitidas {omitidas_dobles} dobles fichadas (mismo usuario, <1 min)")

    if not sin_dobles:
        return []

    # Paso 2: filtrar contra registros ya existentes en DB
    min_ts = min(a.timestamp for a in sin_dobles)
    max_ts = max(a.timestamp for a in sin_dobles)

    db_conf = settings.FICHADAS_DB
    pg_conn = psycopg2.connect(
        host=db_conf["host"], port=db_conf["port"], dbname=db_conf["dbname"],
        user=db_conf["user"], password=db_conf["password"],
        options=db_conf.get("options", ""),
    )
    try:
        with pg_conn.cursor() as cur:
            cur.execute(
                "SELECT idper, hora FROM public.ingresopersonal "
                "WHERE hora BETWEEN %s AND %s",
                (min_ts, max_ts),
            )
            existentes = {(row[0].strip(), row[1]) for row in cur.fetchall()}
    finally:
        pg_conn.close()

    nuevas = [
        a for a in sin_dobles
        if (str(a.user_id).zfill(COL_IDPER), a.timestamp) not in existentes
    ]
    omitidas_db = len(sin_dobles) - len(nuevas)
    if omitidas_db:
        _log(ciclo, nombre, "Dedup",
             f"Omitidas {omitidas_db} fichadas ya presentes en DB")

    return nuevas


def _corregir_anio(attendances, ciclo, nombre):
    """
    Corrige fichadas con fecha futura por un reloj con el año desfasado
    (RTC desincronizado): les pone el año actual, o el anterior si con el
    actual siguen quedando en el futuro.

    Solo se tocan las fichadas posteriores a "ahora" con un año mayor al
    actual. Las de años anteriores NO se modifican: al leer en enero, las
    fichadas de diciembre que siguen en el reloj son legitimas del año
    anterior (antes se les pisaba el año y se insertaban duplicadas con
    fecha futura).
    """
    ahora = datetime.now()
    corregidas = 0
    futuras = 0
    for a in attendances:
        ts = a.timestamp
        if ts <= ahora:
            continue
        if ts.year > ahora.year:
            nuevo = _con_anio(ts, ahora.year)
            if nuevo > ahora:
                nuevo = _con_anio(ts, ahora.year - 1)
            a.timestamp = nuevo
            corregidas += 1
        else:
            futuras += 1
    if corregidas:
        _log(ciclo, nombre, "Corrección año",
             f"Corregido el año en {corregidas} fichadas con fecha futura", advertencia=True)
    if futuras:
        _log(ciclo, nombre, "Corrección año",
             f"{futuras} fichadas con hora posterior a la del servidor (reloj adelantado), "
             "se insertan sin cambios", advertencia=True)
    return attendances


def _con_anio(ts, anio):
    try:
        return ts.replace(year=anio)
    except ValueError:  # 29/02 en un año no bisiesto
        return ts.replace(year=anio, day=28)


def _procesar_reloj(reloj_obj, ciclo):
    """
    Conecta al reloj, lee las fichadas, las persiste y limpia el reloj.
    Retorna (cantidad_fichadas, error_str_o_None).
    """
    nombre   = reloj_obj.nombre
    ip       = reloj_obj.ip
    puerto   = reloj_obj.puerto
    password = reloj_obj.password
    es_lector = reloj_obj.es_lector
    idadm    = reloj_obj.idadm

    _log(ciclo, nombre, "Comienzo",
         f"Mod: ZK - TFT - IP: {ip} - esLector: {es_lector}")

    conn = None
    fichadas_count = 0
    error = None

    try:
        zk = ZK(ip, port=puerto, timeout=5, password=password,
                 force_udp=False, ommit_ping=True)

        _log(ciclo, nombre, "Conectando", "Conectando...")
        conn = zk.connect()
        _log(ciclo, nombre, "Conectando", "Conectado con exito")

        try:
            conn.set_time(datetime.now())
            _log(ciclo, nombre, "Sincronización", "Hora del reloj sincronizada con el servidor")
        except Exception as e:
            _log(ciclo, nombre, "Sincronización", f"No se pudo sincronizar hora: {e}", advertencia=True)

        _log(ciclo, nombre, "Inicializando", "Leyendo registros...")
        attendances = conn.get_attendance()
        cantidad = len(attendances)
        _log(ciclo, nombre, "Inicializando", f"Cantidad de fichadas: {cantidad}")

        # Obtener usuarios para enriquecer el backup txt (no se registra en log)
        try:
            users = conn.get_users()
            usuarios = {u.user_id: u.name for u in users}
        except Exception:
            usuarios = {}

        if cantidad == 0:
            _log(ciclo, nombre, "Inicializando",
                 "Equipo sin registraciones", advertencia=True)
        else:
            attendances = _corregir_anio(attendances, ciclo, nombre)
            nuevas = _filtrar_nuevas_fichadas(attendances, ciclo, nombre)
            if nuevas:
                filepath = _guardar_fichadas(nuevas, idadm, ip, nombre, usuarios)
                _log(ciclo, nombre, "Guardando", f"Fichadas guardadas en: {filepath}")
                _insertar_fichadas(nuevas, idadm, ip, ciclo, nombre,
                                   notificar_sms=reloj_obj.notificar_sms)
                fichadas_count = len(nuevas)
            else:
                _log(ciclo, nombre, "Guardando",
                     f"Sin fichadas nuevas ({cantidad} registros en reloj, todos ya en DB)")

    except Exception as e:
        error = str(e)
        _log(ciclo, nombre, "Error", error, advertencia=True)
    finally:
        if conn:
            try:
                conn.disconnect()
            except Exception:
                pass

    return fichadas_count, error


def _run_ciclo(ciclo_id, reloj_ids=None):
    """
    Funcion que corre en un hilo separado.
    Lee todos los relojes indicados (o todos los activos si reloj_ids=None).
    """
    import django
    from .models import Reloj, CicloLectura

    ciclo = CicloLectura.objects.get(id=ciclo_id)

    if reloj_ids:
        relojes = Reloj.objects.filter(id__in=reloj_ids, activo=True)
    else:
        relojes = Reloj.objects.filter(activo=True)

    ciclo.relojes.set(relojes)

    total_fichadas = 0
    hubo_error = False

    for reloj in relojes:
        count, error = _procesar_reloj(reloj, ciclo)
        total_fichadas += count

        reloj.ultimo_ciclo = timezone.now()
        if error:
            reloj.ultimo_estado = Reloj.ESTADO_ERROR
            reloj.ultimo_error = error
            hubo_error = True
        else:
            reloj.ultimo_estado = Reloj.ESTADO_OK
            reloj.ultimo_error = ""
            reloj.ultimo_ciclo_ok = reloj.ultimo_ciclo
        reloj.save(update_fields=["ultimo_ciclo", "ultimo_ciclo_ok", "ultimo_estado", "ultimo_error"])

    ciclo.fin = timezone.now()
    ciclo.estado = CicloLectura.ESTADO_ERROR if hubo_error else CicloLectura.ESTADO_EXITOSO
    ciclo.total_fichadas = total_fichadas
    ciclo.save(update_fields=["fin", "estado", "total_fichadas"])

    _log(ciclo, "---", "---",
         f"Fin ciclo. {total_fichadas} fichadas totales.")


# Registro de hilos activos para evitar ejecuciones simultaneas
_lock = threading.Lock()
_hilo_activo = None


def hay_ciclo_en_progreso():
    """Devuelve True si hay un ciclo corriendo en este momento."""
    global _hilo_activo
    with _lock:
        return _hilo_activo is not None and _hilo_activo.is_alive()


def leer_registros_reloj(reloj_obj):
    """
    Lee los registros almacenados en el reloj sin modificarlo.
    Retorna (lista_de_dicts, None) o (None, mensaje_error).
    """
    PUNCH_LABELS = {1: "Entrada", 2: "Salida", 3: "Almuerzo", 4: "Regreso"}
    conn = None
    try:
        zk = ZK(reloj_obj.ip, port=reloj_obj.puerto, timeout=5,
                password=reloj_obj.password, force_udp=False, ommit_ping=True)
        conn = zk.connect()
        attendances = conn.get_attendance()
        try:
            users = conn.get_users()
            usuarios = {u.user_id: u.name for u in users}
        except Exception:
            usuarios = {}
        registros = [
            {
                "user_id": str(a.user_id).zfill(COL_IDPER),
                "nombre": usuarios.get(a.user_id, ""),
                "timestamp": a.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                "tipo": PUNCH_LABELS.get(punch_to_idtctrlper(a.punch), str(a.punch)),
            }
            for a in sorted(attendances, key=lambda x: x.timestamp, reverse=True)
        ]
        return registros, None
    except Exception as e:
        return None, str(e)
    finally:
        if conn:
            try:
                conn.disconnect()
            except Exception:
                pass


def ping_reloj(reloj_obj):
    """
    Verifica conectividad con el reloj sin realizar ningún cambio.
    Retorna (True, None) si responde, o (False, mensaje_error) si falla.
    """
    conn = None
    try:
        zk = ZK(reloj_obj.ip, port=reloj_obj.puerto, timeout=5,
                password=reloj_obj.password, force_udp=False, ommit_ping=True)
        conn = zk.connect()
        return True, None
    except Exception as e:
        return False, str(e)
    finally:
        if conn:
            try:
                conn.disconnect()
            except Exception:
                pass


def limpiar_reloj(reloj_obj):
    """
    Conecta al reloj y borra todos los registros de asistencia locales.
    Retorna (True, None) si tuvo éxito, o (False, mensaje_error) si falló.
    """
    conn = None
    try:
        zk = ZK(reloj_obj.ip, port=reloj_obj.puerto, timeout=5,
                password=reloj_obj.password, force_udp=False, ommit_ping=True)
        conn = zk.connect()
        conn.clear_attendance()
        return True, None
    except Exception as e:
        return False, str(e)
    finally:
        if conn:
            try:
                conn.disconnect()
            except Exception:
                pass


def reiniciar_reloj(reloj_obj):
    """
    Conecta al reloj y envía el comando de reinicio.
    Retorna (True, None) si tuvo éxito, o (False, mensaje_error) si falló.
    """
    conn = None
    try:
        zk = ZK(reloj_obj.ip, port=reloj_obj.puerto, timeout=5,
                password=reloj_obj.password, force_udp=False, ommit_ping=True)
        conn = zk.connect()
        conn.restart()
        return True, None
    except Exception as e:
        return False, str(e)
    finally:
        if conn:
            try:
                conn.disconnect()
            except Exception:
                pass


def iniciar_ciclo(reloj_ids=None):
    """
    Inicia un ciclo de lectura en un hilo en segundo plano.
    Retorna (ciclo_id, error_str).
    Si ya hay un ciclo en progreso, retorna (None, mensaje).
    """
    global _hilo_activo

    with _lock:
        if _hilo_activo is not None and _hilo_activo.is_alive():
            return None, "Ya hay un ciclo de lectura en progreso"

        from .models import CicloLectura
        ciclo = CicloLectura.objects.create()

        hilo = threading.Thread(
            target=_run_ciclo,
            args=(ciclo.id, reloj_ids),
            daemon=True,
            name=f"ciclo-{ciclo.id}",
        )
        _hilo_activo = hilo
        hilo.start()

    return ciclo.id, None
