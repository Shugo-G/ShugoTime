"""
Auditoria de acciones de usuarios: una linea por accion en settings.AUDITORIA_LOG
(data/auditoria.log en el contenedor), con el formato:

    fecha | usuario | rol | ip | accion | detalle

La configuracion del archivo esta en LOGGING (logger "auditoria") en settings.py.
"""
import logging

_logger = logging.getLogger("auditoria")


def _ip(request):
    # Detras de Nginx Proxy Manager la IP real viene en X-Forwarded-For
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "-")


def _limpiar(texto):
    # Evita que un valor con saltos de linea o "|" rompa el formato del archivo
    return str(texto).replace("\n", " ").replace("|", "/")


def registrar(request, accion, detalle="", usuario=None, rol=None):
    """Registra una accion hecha por un usuario. `usuario`/`rol` sobreescriben a los de
    la sesion (ej. en el login, donde todavia no hay usuario autenticado)."""
    from .auth import rol_de

    user = getattr(request, "user", None)
    if usuario is None and user is not None and user.is_authenticated:
        usuario = user.username
        rol = rol_de(user)
    _logger.info(
        "%s | %s | %s | %s | %s",
        _limpiar(usuario or "anonimo"), rol or "-", _ip(request), _limpiar(accion), _limpiar(detalle),
    )


def registrar_sistema(accion, detalle=""):
    """Registra una accion automatica (ej. ciclo disparado por una tarea programada)."""
    _logger.info("sistema | - | - | %s | %s", _limpiar(accion), _limpiar(detalle))


def cambios(antes, despues, ocultos=()):
    """Describe las diferencias entre dos dicts campo->valor ("campo: a -> b, ...").
    Los campos en `ocultos` se informan como modificados sin mostrar el valor."""
    partes = []
    for campo, valor in despues.items():
        anterior = antes.get(campo)
        if anterior == valor:
            continue
        if campo in ocultos:
            partes.append(f"{campo}: (modificado)")
        else:
            partes.append(f"{campo}: {anterior} -> {valor}")
    return ", ".join(partes) or "sin cambios"


def describir(valores, ocultos=()):
    """Describe un dict campo->valor ("campo=valor, ...") ocultando los campos sensibles."""
    return ", ".join(f"{c}={'***' if c in ocultos else v}" for c, v in valores.items())
