import os

import psycopg2
from django.conf import settings
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.db.models import Count
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Reloj, CicloLectura, LogEntry, TareaProgramada, NotificacionSms
from .serializers import (
    RelojSerializer, CicloLecturaSerializer, LogEntrySerializer, TareaProgramadaSerializer,
    NotificacionSmsSerializer,
)
from . import auditoria, zk_reader
from .auth import rol_de
from .db import conectar_personal
from .permissions import EsAdministrador, EsRRHHoAdministrador


class LoginView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        username = request.data.get('username', '').strip()
        password = request.data.get('password', '')
        user = authenticate(request._request, username=username, password=password)
        rol = rol_de(user) if user else None
        if user and user.is_active and rol:
            auth_login(request._request, user)
            auditoria.registrar(request, "Inicio de sesion", usuario=user.username, rol=rol)
            return Response({'username': user.username, 'nombre': _nombre_visible(user), 'rol': rol})
        auditoria.registrar(request, "Inicio de sesion fallido", usuario=username or "-")
        return Response(
            {'error': 'Usuario o contraseña incorrectos, o sin permiso para ShugoTime'},
            status=status.HTTP_401_UNAUTHORIZED,
        )


class LogoutView(APIView):
    permission_classes = []

    def post(self, request):
        if request.user.is_authenticated:
            auditoria.registrar(request, "Cierre de sesion")
        auth_logout(request._request)
        return Response({'ok': True})


class MeView(APIView):
    # Usa SessionAuthentication (default): con authentication_classes = [] DRF
    # reemplaza el usuario de la sesion por AnonymousUser.
    permission_classes = []

    def get(self, request):
        u = request.user
        rol = rol_de(u)
        if rol:
            return Response({'authenticated': True, 'username': u.username,
                             'nombre': _nombre_visible(u), 'rol': rol})
        return Response({'authenticated': False})


def _nombre_visible(user):
    return f"{user.first_name} {user.last_name}".strip() or user.username


class RelojViewSet(viewsets.ModelViewSet):
    queryset = Reloj.objects.all()
    serializer_class = RelojSerializer

    # RRHH puede consultar relojes, leer sus registros y habilitar/deshabilitar
    # sus notificaciones SMS; el resto es de administrador
    _ACCIONES_RRHH = {"list", "retrieve", "registros", "notificar_sms"}

    def get_permissions(self):
        if self.action in self._ACCIONES_RRHH:
            return [EsRRHHoAdministrador()]
        return [EsAdministrador()]

    _CAMPOS_AUDITORIA = ["nombre", "ip", "puerto", "password", "idadm", "es_lector", "activo", "notificar_sms"]

    def _valores(self, reloj):
        return {c: getattr(reloj, c) for c in self._CAMPOS_AUDITORIA}

    def perform_create(self, serializer):
        reloj = serializer.save()
        auditoria.registrar(self.request, "Reloj creado",
                            auditoria.describir(self._valores(reloj), ocultos={"password"}))

    def perform_update(self, serializer):
        antes = self._valores(serializer.instance)
        reloj = serializer.save()
        auditoria.registrar(self.request, "Reloj modificado",
                            f"{reloj.nombre}: " + auditoria.cambios(antes, self._valores(reloj), ocultos={"password"}))

    def perform_destroy(self, instance):
        detalle = f"{instance.nombre} ({instance.ip}:{instance.puerto})"
        instance.delete()
        auditoria.registrar(self.request, "Reloj eliminado", detalle)

    @action(detail=True, methods=["post"], url_path="leer")
    def leer(self, request, pk=None):
        """Dispara la lectura de un reloj especifico."""
        reloj = self.get_object()
        if not reloj.activo:
            return Response(
                {"error": "El reloj esta inactivo"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        ciclo_id, error = zk_reader.iniciar_ciclo(reloj_ids=[reloj.id])
        if error:
            return Response({"error": error}, status=status.HTTP_409_CONFLICT)
        auditoria.registrar(request, "Lectura de reloj iniciada", f"{reloj.nombre} (ciclo #{ciclo_id})")
        return Response({"ciclo_id": ciclo_id}, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"], url_path="notificar-sms")
    def notificar_sms(self, request, pk=None):
        """Habilita/deshabilita el envio de SMS a los agentes que fichan en este reloj."""
        valor = request.data.get("notificar_sms")
        if not isinstance(valor, bool):
            return Response({"error": "notificar_sms debe ser true o false"},
                            status=status.HTTP_400_BAD_REQUEST)
        reloj = self.get_object()
        if reloj.notificar_sms != valor:
            reloj.notificar_sms = valor
            reloj.save(update_fields=["notificar_sms", "fecha_modificacion"])
            auditoria.registrar(request,
                                "SMS de reloj habilitado" if valor else "SMS de reloj deshabilitado",
                                reloj.nombre)
        return Response(self.get_serializer(reloj).data)

    @action(detail=True, methods=["get"], url_path="registros")
    def registros(self, request, pk=None):
        """Lee los registros almacenados en el reloj sin modificarlo."""
        reloj = self.get_object()
        if not reloj.activo:
            return Response(
                {"error": "El reloj está inactivo"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        records, error = zk_reader.leer_registros_reloj(reloj)
        if error:
            return Response({"error": error}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({"registros": records, "total": len(records)})

    @action(detail=True, methods=["post"], url_path="ping")
    def ping(self, request, pk=None):
        """Verifica conectividad con el reloj sin realizar cambios."""
        reloj = self.get_object()
        if not reloj.activo:
            return Response(
                {"error": "El reloj está inactivo"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        success, error = zk_reader.ping_reloj(reloj)
        auditoria.registrar(request, "Ping a reloj", f"{reloj.nombre}: {'OK' if success else error}")
        if not success:
            return Response({"error": error}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({"ok": True}, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="reiniciar")
    def reiniciar(self, request, pk=None):
        """Envía el comando de reinicio al reloj."""
        reloj = self.get_object()
        if not reloj.activo:
            return Response(
                {"error": "El reloj está inactivo"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        success, error = zk_reader.reiniciar_reloj(reloj)
        auditoria.registrar(request, "Reinicio de reloj", f"{reloj.nombre}: {'enviado' if success else error}")
        if not success:
            return Response({"error": error}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({"ok": True}, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="leer-todos")
    def leer_todos(self, request):
        """Dispara la lectura de todos los relojes activos."""
        ciclo_id, error = zk_reader.iniciar_ciclo()
        if error:
            return Response({"error": error}, status=status.HTTP_409_CONFLICT)
        auditoria.registrar(request, "Lectura de todos los relojes iniciada", f"ciclo #{ciclo_id}")
        return Response({"ciclo_id": ciclo_id}, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"], url_path="limpiar")
    def limpiar(self, request, pk=None):
        """Borra los registros de asistencia locales de un reloj. Requiere password."""
        password = request.data.get("password", "")
        user = authenticate(request._request, username=request.user.username, password=password)
        reloj = self.get_object()
        if user is None:
            auditoria.registrar(request, "Limpieza de reloj rechazada", f"{reloj.nombre}: contraseña incorrecta")
            return Response({"error": "Contraseña incorrecta"}, status=status.HTTP_403_FORBIDDEN)
        if not reloj.activo:
            return Response({"error": "El reloj está inactivo"}, status=status.HTTP_400_BAD_REQUEST)
        success, error = zk_reader.limpiar_reloj(reloj)
        auditoria.registrar(request, "Limpieza de reloj", f"{reloj.nombre}: {'OK' if success else error}")
        if not success:
            return Response({"error": error}, status=status.HTTP_502_BAD_GATEWAY)
        return Response({"ok": True})

    @action(detail=False, methods=["post"], url_path="limpiar-todos")
    def limpiar_todos(self, request):
        """Borra los registros de asistencia en todos los relojes activos. Requiere password."""
        password = request.data.get("password", "")
        user = authenticate(request._request, username=request.user.username, password=password)
        if user is None:
            auditoria.registrar(request, "Limpieza de todos los relojes rechazada", "contraseña incorrecta")
            return Response({"error": "Contraseña incorrecta"}, status=status.HTTP_403_FORBIDDEN)
        relojes = Reloj.objects.filter(activo=True)
        resultados = []
        for reloj in relojes:
            success, error = zk_reader.limpiar_reloj(reloj)
            resultados.append({"nombre": reloj.nombre, "ok": success, "error": error})
        auditoria.registrar(request, "Limpieza de todos los relojes", ", ".join(
            f"{r['nombre']}: {'OK' if r['ok'] else r['error']}" for r in resultados) or "sin relojes activos")
        return Response({"resultados": resultados})


class CicloLecturaViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = CicloLectura.objects.all().prefetch_related("relojes").order_by("-inicio")
    serializer_class = CicloLecturaSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        limite = self.request.query_params.get("limite")
        if limite:
            try:
                qs = qs[: int(limite)]
            except (ValueError, TypeError):
                pass
        return qs


class LogEntryViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = LogEntrySerializer

    def get_queryset(self):
        qs = LogEntry.objects.all().order_by("-id")

        ciclo_id = self.request.query_params.get("ciclo")
        if ciclo_id:
            qs = qs.filter(ciclo_id=ciclo_id)

        after_id = self.request.query_params.get("after_id")
        if after_id:
            qs = qs.filter(id__gt=int(after_id))

        reloj = self.request.query_params.get("reloj")
        if reloj:
            qs = qs.filter(reloj_nombre__icontains=reloj)

        solo_advertencias = self.request.query_params.get("advertencias")
        if solo_advertencias == "1":
            qs = qs.filter(advertencia=True)

        return qs


class _PaginacionSms(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


class NotificacionSmsViewSet(viewsets.ReadOnlyModelViewSet):
    """Historial de notificaciones SMS (httpSMS), independiente de los logs de ciclo."""
    serializer_class = NotificacionSmsSerializer
    pagination_class = _PaginacionSms

    def _filtrar(self, qs):
        """Filtros comunes al listado y al resumen (todos menos el estado)."""
        params = self.request.query_params

        ciclo_id = params.get("ciclo")
        if ciclo_id:
            qs = qs.filter(ciclo_id=ciclo_id)

        reloj = params.get("reloj")
        if reloj:
            qs = qs.filter(reloj_nombre=reloj)

        legajo = params.get("legajo", "").strip()
        if legajo:
            qs = qs.filter(idper__icontains=legajo)

        nombre = params.get("nombre", "").strip()
        if nombre:
            qs = qs.filter(nombre__icontains=nombre)

        fecha = params.get("fecha", "").strip()
        if fecha:
            qs = qs.filter(timestamp__date=fecha)

        return qs

    def get_queryset(self):
        qs = self._filtrar(NotificacionSms.objects.all())
        estado = self.request.query_params.get("estado")
        if estado:
            qs = qs.filter(estado=estado)
        return qs.order_by("-timestamp", "-id")

    @action(detail=False, methods=["get"])
    def resumen(self, request):
        """Cantidad de notificaciones por estado, con los mismos filtros del listado."""
        conteos = {e: 0 for e, _ in NotificacionSms.ESTADOS}
        for fila in self._filtrar(NotificacionSms.objects.all()).values("estado").annotate(n=Count("id")):
            conteos[fila["estado"]] = fila["n"]
        return Response(conteos)


class AgentesSmsView(viewsets.ViewSet):
    """
    Agentes activos (persons.statusper = 0) y su habilitacion para recibir SMS
    (persons_data.notif_cel). Permite activar/desactivar la notificacion.
    """
    permission_classes = [EsRRHHoAdministrador]

    # DISTINCT ON por si un legajo tiene mas de una fila en persons_data
    _SQL = """
        SELECT DISTINCT ON (p.idper)
               p.idper, TRIM(p.nombre), TRIM(p.apellido),
               pd.idper IS NOT NULL, pd.telefonos, COALESCE(pd.notif_cel, false)
        FROM public.persons p
        LEFT JOIN public.persons_data pd ON pd.idper = p.idper
        WHERE p.statusper = 0 {extra}
        ORDER BY p.idper, pd.updated DESC NULLS LAST
    """

    @staticmethod
    def _serializar(row):
        idper, nombre, apellido, tiene_datos, celular, notif_cel = row
        return {
            "idper": idper.strip(),
            "nombre": f"{apellido or ''}, {nombre or ''}".strip(", "),
            "tiene_datos": tiene_datos,
            "celular": celular or "",
            "celular_normalizado": zk_reader.normalizar_telefono(celular),
            "notif_cel": notif_cel,
        }

    def list(self, request):
        try:
            pg = conectar_personal()
            try:
                with pg, pg.cursor() as cur:
                    cur.execute(self._SQL.format(extra=""))
                    rows = cur.fetchall()
            finally:
                pg.close()
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        agentes = sorted((self._serializar(r) for r in rows), key=lambda a: a["nombre"])
        return Response(agentes)

    def partial_update(self, request, pk=None):
        notif_cel = request.data.get("notif_cel")
        if not isinstance(notif_cel, bool):
            return Response({"error": "notif_cel debe ser true o false"},
                            status=status.HTTP_400_BAD_REQUEST)
        sql_agente = self._SQL.format(extra="AND p.idper = %s")
        try:
            pg = conectar_personal()
            try:
                with pg, pg.cursor() as cur:
                    cur.execute(sql_agente, [pk])
                    row = cur.fetchone()
                    if row is None:
                        return Response({"error": "Agente inexistente o inactivo"},
                                        status=status.HTTP_404_NOT_FOUND)
                    if not row[3]:
                        return Response({"error": "El agente no tiene datos personales cargados (persons_data)"},
                                        status=status.HTTP_409_CONFLICT)
                    cur.execute("UPDATE public.persons_data SET notif_cel = %s WHERE idper = %s",
                                [notif_cel, pk])
                    cur.execute(sql_agente, [pk])
                    row = cur.fetchone()
            finally:
                pg.close()
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        agente = self._serializar(row)
        auditoria.registrar(request, "SMS habilitado" if notif_cel else "SMS deshabilitado",
                            f"legajo {agente['idper'].lstrip('0')} ({agente['nombre']})")
        return Response(agente)


class FichadasView(viewsets.ViewSet):
    """Consulta y filtra fichadas desde la tabla ingresopersonal (PostgreSQL)."""
    permission_classes = [EsRRHHoAdministrador]

    _TIPO_MAP = {1: 'Entrada', 2: 'Salida', 3: 'Almuerzo', 4: 'Regreso'}
    _LIMITE = 500

    def list(self, request):
        reloj_filtro  = request.query_params.get('reloj', '').strip()
        legajo_raw    = request.query_params.get('legajo', '').strip()
        nombre_filtro = request.query_params.get('nombre', '').strip()
        fecha_desde   = request.query_params.get('fecha_desde', '').strip()
        fecha_hasta   = request.query_params.get('fecha_hasta', '').strip()

        legajo_filtro = ''
        if legajo_raw:
            try:
                legajo_filtro = str(int(legajo_raw)).zfill(11)
            except ValueError:
                legajo_filtro = legajo_raw.zfill(11)

        todos_relojes = list(Reloj.objects.all())
        # clave (ip, idadm) para distinguir relojes con la misma IP pero distinto puerto
        ip_idadm_to_nombre = {(r.ip, r.idadm): r.nombre for r in todos_relojes}
        relojes_disponibles = sorted(r.nombre for r in todos_relojes)

        conditions = []
        params = []

        if legajo_filtro:
            conditions.append("i.idper = %s")
            params.append(legajo_filtro)

        if fecha_desde:
            conditions.append("i.hora::date >= %s")
            params.append(fecha_desde)

        if fecha_hasta:
            conditions.append("i.hora::date <= %s")
            params.append(fecha_hasta)

        if nombre_filtro:
            conditions.append(
                "TRIM(COALESCE(p.nombre,'') || ' ' || COALESCE(p.apellido,'')) ILIKE %s"
            )
            params.append(f"%{nombre_filtro}%")

        if reloj_filtro:
            pares = [(r.ip, r.idadm) for r in todos_relojes if r.nombre == reloj_filtro]
            if not pares:
                return Response({
                    'total': 0, 'mostrados': 0,
                    'relojes_disponibles': relojes_disponibles,
                    'registros': [],
                })
            # (ip, idadm) para no confundir relojes con la misma IP
            cond_pares = ' OR '.join(['(i.ip = %s AND i.idadm = %s)'] * len(pares))
            conditions.append(f"({cond_pares})")
            for ip, idadm in pares:
                params.extend([ip, idadm])

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        db_conf = settings.FICHADAS_DB
        try:
            pg = psycopg2.connect(
                host=db_conf["host"], port=db_conf["port"],
                dbname=db_conf["dbname"], user=db_conf["user"],
                password=db_conf["password"], options=db_conf.get("options", ""),
            )
            with pg:
                with pg.cursor() as cur:
                    cur.execute(
                        f"SELECT COUNT(*) FROM public.ingresopersonal i "
                        f"LEFT JOIN public.persons p ON p.idper = i.idper "
                        f"{where}",
                        params,
                    )
                    total = cur.fetchone()[0]

                    cur.execute(
                        f"SELECT i.idper, i.hora, i.idtctrlper, i.ip, i.idadm, "
                        f"TRIM(COALESCE(p.nombre,'')) || ' ' || TRIM(COALESCE(p.apellido,'')) "
                        f"FROM public.ingresopersonal i "
                        f"LEFT JOIN public.persons p ON p.idper = i.idper "
                        f"{where} "
                        f"ORDER BY i.hora DESC LIMIT %s",
                        params + [self._LIMITE],
                    )
                    rows = cur.fetchall()
            pg.close()
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        registros = [
            {
                'legajo': (idper or '').strip(),
                'nombre': (nombre or '').strip(),
                'hora':   hora.strftime('%Y-%m-%d %H:%M:%S.000') if hora else '',
                'tipo':   self._TIPO_MAP.get(idtctrlper, str(idtctrlper)),
                'reloj':  ip_idadm_to_nombre.get((ip, idadm), ip),
            }
            for idper, hora, idtctrlper, ip, idadm, nombre in rows
        ]

        return Response({
            'total':               total,
            'mostrados':           len(registros),
            'relojes_disponibles': relojes_disponibles,
            'registros':           registros,
        })


class TareaProgramadaViewSet(viewsets.ModelViewSet):
    queryset = TareaProgramada.objects.all().prefetch_related("relojes")
    serializer_class = TareaProgramadaSerializer

    @staticmethod
    def _valores(tarea):
        return {
            "nombre": tarea.nombre,
            "expresion_cron": tarea.expresion_cron,
            "relojes": sorted(tarea.relojes.values_list("nombre", flat=True)) or "todos",
            "activo": tarea.activo,
        }

    def perform_create(self, serializer):
        tarea = serializer.save()
        auditoria.registrar(self.request, "Programacion creada", auditoria.describir(self._valores(tarea)))

    def perform_update(self, serializer):
        antes = self._valores(serializer.instance)
        tarea = serializer.save()
        auditoria.registrar(self.request, "Programacion modificada",
                            f"{tarea.nombre}: " + auditoria.cambios(antes, self._valores(tarea)))

    def perform_destroy(self, instance):
        detalle = f"{instance.nombre} ({instance.expresion_cron})"
        instance.delete()
        auditoria.registrar(self.request, "Programacion eliminada", detalle)

    @action(detail=True, methods=["post"], url_path="toggle")
    def toggle(self, request, pk=None):
        tarea = self.get_object()
        tarea.activo = not tarea.activo
        tarea.save(update_fields=["activo", "fecha_modificacion"])
        auditoria.registrar(request, "Programacion activada" if tarea.activo else "Programacion pausada",
                            f"{tarea.nombre} ({tarea.expresion_cron})")
        return Response({"activo": tarea.activo})


class HubView(APIView):
    """Endpoint consolidado para integracion con otras apps (ShugoHub, etc.)."""
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        from django.utils import timezone as tz

        relojes_activos = Reloj.objects.filter(activo=True).order_by("nombre")
        relojes_con_error = relojes_activos.filter(ultimo_estado=Reloj.ESTADO_ERROR).count()
        relojes_ok = relojes_activos.filter(ultimo_estado=Reloj.ESTADO_OK).count()

        ultimo_ciclo = (
            CicloLectura.objects.exclude(estado=CicloLectura.ESTADO_EN_PROGRESO)
            .order_by("-inicio")
            .first()
        )

        def fmt(dt):
            if dt:
                return tz.localtime(dt).strftime("%d/%m/%Y %H:%M:%S")
            return None

        relojes_data = [
            {
                "nombre": r.nombre,
                "ip": r.ip,
                "puerto": r.puerto,
                "idadm": r.idadm,
                "estado": r.ultimo_estado,
                "ultimo_ciclo_ok": fmt(r.ultimo_ciclo_ok),
            }
            for r in relojes_activos
        ]

        return Response({
            "relojes_ok": relojes_ok,
            "relojes_con_error": relojes_con_error,
            "ultimo_ciclo_inicio": fmt(ultimo_ciclo.inicio) if ultimo_ciclo else None,
            "ultimo_ciclo_fichadas": ultimo_ciclo.total_fichadas if ultimo_ciclo else None,
            "relojes": relojes_data,
        })


class EstadoView(viewsets.ViewSet):
    """Endpoint de estado general de la aplicacion."""
    permission_classes = [EsRRHHoAdministrador]

    def list(self, request):
        en_progreso = zk_reader.hay_ciclo_en_progreso()

        ciclo_activo = None
        if en_progreso:
            ciclo_obj = (
                CicloLectura.objects.filter(estado=CicloLectura.ESTADO_EN_PROGRESO)
                .order_by("-inicio")
                .first()
            )
            if ciclo_obj:
                ciclo_activo = CicloLecturaSerializer(ciclo_obj).data

        ultimo_ciclo = (
            CicloLectura.objects.exclude(estado=CicloLectura.ESTADO_EN_PROGRESO)
            .order_by("-inicio")
            .first()
        )

        return Response(
            {
                "en_progreso": en_progreso,
                "ciclo_activo": ciclo_activo,
                "ultimo_ciclo": CicloLecturaSerializer(ultimo_ciclo).data if ultimo_ciclo else None,
                "total_relojes": Reloj.objects.count(),
                "relojes_activos": Reloj.objects.filter(activo=True).count(),
                "relojes_con_error": Reloj.objects.filter(
                    ultimo_estado=Reloj.ESTADO_ERROR
                ).count(),
            }
        )
