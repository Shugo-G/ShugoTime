from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    RelojViewSet, CicloLecturaViewSet, LogEntryViewSet,
    EstadoView, FichadasView, TareaProgramadaViewSet,
    LoginView, LogoutView, MeView, HubView, NotificacionSmsViewSet, AgentesSmsView,
)

router = DefaultRouter()
router.register(r"relojes",           RelojViewSet,           basename="reloj")
router.register(r"ciclos",            CicloLecturaViewSet,    basename="ciclo")
router.register(r"logs",              LogEntryViewSet,        basename="log")
router.register(r"estado",            EstadoView,             basename="estado")
router.register(r"fichadas",          FichadasView,           basename="fichadas")
router.register(r"tareas",            TareaProgramadaViewSet, basename="tarea")
router.register(r"notificaciones-sms", NotificacionSmsViewSet, basename="notificacion-sms")
router.register(r"agentes-sms",        AgentesSmsView,         basename="agente-sms")

urlpatterns = [
    path("", include(router.urls)),
    path("login/",  LoginView.as_view(),  name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("me/",     MeView.as_view(),     name="me"),
    path("hub/",    HubView.as_view(),    name="hub"),
]
