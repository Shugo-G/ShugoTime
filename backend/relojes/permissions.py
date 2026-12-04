from rest_framework.permissions import BasePermission

from .auth import ROL_ADMIN, ROL_RRHH, rol_de


class EsAdministrador(BasePermission):
    """Vista completa: solo rol administrador."""

    def has_permission(self, request, view):
        return rol_de(request.user) == ROL_ADMIN


class EsRRHHoAdministrador(BasePermission):
    """Vista reducida: recursos-humanos y administrador."""

    def has_permission(self, request, view):
        return rol_de(request.user) in (ROL_ADMIN, ROL_RRHH)
