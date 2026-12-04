"""
Autenticacion contra los usuarios del sistema de personal (tablas user,
user_roles y roles de la base PostgreSQL, generadas por una app Yii2).

Solo pueden ingresar usuarios activos (user.status = 10) con rol
administrador o recursos-humanos. Al autenticarse se crea/actualiza un
usuario Django espejo, sin clave utilizable, cuyo grupo indica el rol.

Los usuarios locales de Django (con clave propia, ej "admin") siguen
funcionando via ModelBackend como acceso de emergencia, con rol administrador
si son staff/superuser, o con el rol del grupo que tengan asignado.
"""
import logging

import bcrypt
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import Group, User

from .db import conectar_personal

logger = logging.getLogger(__name__)

ROL_ADMIN = "administrador"
ROL_RRHH = "recursos-humanos"

# roles.idrol -> rol en ShugoTime
ROLES_PERMITIDOS = {1: ROL_ADMIN, 6: ROL_RRHH}

USUARIO_ACTIVO = 10  # user.status de Yii2

_SQL_USUARIO = """
    SELECT u.password_hash, u.email, ur.idrol,
           TRIM(COALESCE(p.nombre, '')), TRIM(COALESCE(p.apellido, ''))
    FROM public."user" u
    JOIN public.user_roles ur ON ur.iduser = u.id
    LEFT JOIN public.admins a ON a.loginadm = u.username
    LEFT JOIN public.persons p ON p.idper = a.idper
    WHERE u.username = %s AND u.status = %s AND ur.idrol = ANY(%s)
"""


def rol_de(user):
    """Rol de ShugoTime del usuario (ROL_ADMIN, ROL_RRHH) o None si no tiene acceso."""
    if not user or not user.is_authenticated:
        return None
    grupos = set(user.groups.values_list("name", flat=True))
    if ROL_ADMIN in grupos:
        return ROL_ADMIN
    if ROL_RRHH in grupos:
        return ROL_RRHH
    if user.has_usable_password() and (user.is_staff or user.is_superuser):
        # Usuario local de Django sin grupo (ej "admin"): acceso de emergencia
        return ROL_ADMIN
    return None


def _clave_valida(password, password_hash):
    # Yii2 genera hashes bcrypt con prefijo $2y$, equivalente a $2b$
    if password_hash.startswith("$2y$"):
        password_hash = "$2b$" + password_hash[4:]
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


class PersonalBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or not password:
            return None

        # Un usuario local con clave propia se autentica solo por ModelBackend
        local = User.objects.filter(username=username).first()
        if local and local.has_usable_password():
            return None

        try:
            pg = conectar_personal()
            try:
                with pg, pg.cursor() as cur:
                    cur.execute(_SQL_USUARIO, [username, USUARIO_ACTIVO, list(ROLES_PERMITIDOS)])
                    filas = cur.fetchall()
            finally:
                pg.close()
        except Exception as e:
            logger.error("Login de %s: error consultando la base de personal: %s", username, e)
            return None

        if not filas or not _clave_valida(password, filas[0][0]):
            return None

        roles = {ROLES_PERMITIDOS[f[2]] for f in filas}
        rol = ROL_ADMIN if ROL_ADMIN in roles else ROL_RRHH
        _, email, _, nombre, apellido = filas[0]

        user = local or User(username=username)
        user.set_unusable_password()
        user.email = email or ""
        user.first_name = nombre[:150]
        user.last_name = apellido[:150]
        user.is_staff = False
        user.is_superuser = False
        user.is_active = True
        user.save()
        user.groups.set([Group.objects.get_or_create(name=rol)[0]])

        logger.info("Login de %s con rol %s", username, rol)
        return user if self.user_can_authenticate(user) else None
