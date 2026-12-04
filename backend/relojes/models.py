from django.db import models
from django.utils import timezone


class Reloj(models.Model):
    ESTADO_OK = "ok"
    ESTADO_ERROR = "error"
    ESTADO_PENDIENTE = "pendiente"
    ESTADOS = [
        (ESTADO_OK, "OK"),
        (ESTADO_ERROR, "Error"),
        (ESTADO_PENDIENTE, "Pendiente"),
    ]

    nombre = models.CharField(max_length=100, unique=True, verbose_name="Nombre")
    ip = models.CharField(max_length=45, verbose_name="Direccion IP")
    puerto = models.IntegerField(default=4370, verbose_name="Puerto")
    password = models.IntegerField(default=0, verbose_name="Password")
    idadm = models.IntegerField(default=0, verbose_name="ID Administracion")
    es_lector = models.BooleanField(default=False, verbose_name="Es solo lector")
    activo = models.BooleanField(default=True, verbose_name="Activo")
    notificar_sms = models.BooleanField(
        default=True, verbose_name="Notificar por SMS",
        help_text="Enviar SMS a los agentes que fichan en este reloj",
    )

    # Estado calculado tras la ultima lectura
    ultimo_ciclo = models.DateTimeField(null=True, blank=True, verbose_name="Ultimo ciclo")
    ultimo_ciclo_ok = models.DateTimeField(null=True, blank=True, verbose_name="Ultimo ciclo exitoso")
    ultimo_estado = models.CharField(
        max_length=20, choices=ESTADOS, default=ESTADO_PENDIENTE, verbose_name="Ultimo estado"
    )
    ultimo_error = models.TextField(blank=True, verbose_name="Ultimo error")

    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_modificacion = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Reloj"
        verbose_name_plural = "Relojes"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class CicloLectura(models.Model):
    ESTADO_EN_PROGRESO = "en_progreso"
    ESTADO_EXITOSO = "exitoso"
    ESTADO_ERROR = "error"
    ESTADOS = [
        (ESTADO_EN_PROGRESO, "En progreso"),
        (ESTADO_EXITOSO, "Exitoso"),
        (ESTADO_ERROR, "Error"),
    ]

    relojes = models.ManyToManyField(Reloj, blank=True, verbose_name="Relojes")
    inicio = models.DateTimeField(auto_now_add=True, verbose_name="Inicio")
    fin = models.DateTimeField(null=True, blank=True, verbose_name="Fin")
    estado = models.CharField(
        max_length=20, choices=ESTADOS, default=ESTADO_EN_PROGRESO, verbose_name="Estado"
    )
    total_fichadas = models.IntegerField(default=0, verbose_name="Total fichadas")

    class Meta:
        verbose_name = "Ciclo de lectura"
        verbose_name_plural = "Ciclos de lectura"
        ordering = ["-inicio"]

    def __str__(self):
        return f"Ciclo {self.id} - {self.inicio.strftime('%d/%m/%Y %H:%M')} ({self.estado})"

    @property
    def duracion_segundos(self):
        if self.fin:
            return int((self.fin - self.inicio).total_seconds())
        return None


class TareaProgramada(models.Model):
    nombre = models.CharField(max_length=200, verbose_name="Nombre")
    expresion_cron = models.CharField(max_length=100, verbose_name="Expresión CRON")
    relojes = models.ManyToManyField(Reloj, blank=True, verbose_name="Relojes")
    activo = models.BooleanField(default=True, verbose_name="Activo")
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_modificacion = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Tarea programada"
        verbose_name_plural = "Tareas programadas"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class LogEntry(models.Model):
    ciclo = models.ForeignKey(
        CicloLectura, on_delete=models.CASCADE, related_name="logs", verbose_name="Ciclo"
    )
    reloj_nombre = models.CharField(max_length=100, verbose_name="Reloj")
    timestamp = models.DateTimeField(default=timezone.now, verbose_name="Fecha/Hora")
    operacion = models.CharField(max_length=100, verbose_name="Operacion")
    detalle = models.TextField(verbose_name="Detalle")
    advertencia = models.BooleanField(default=False, verbose_name="Advertencia")

    class Meta:
        verbose_name = "Entrada de log"
        verbose_name_plural = "Entradas de log"
        ordering = ["id"]

    def __str__(self):
        return f"[{self.timestamp.strftime('%d/%m/%Y %H:%M:%S')}] {self.reloj_nombre} - {self.operacion}"


class NotificacionSms(models.Model):
    """
    Registro independiente de los envios de SMS (httpSMS) al registrar fichadas.
    Se mantiene separado de LogEntry/CicloLectura para no mezclar la
    trazabilidad de notificaciones con los logs operativos de lectura ZK.

    Funciona tambien como cola persistente: el ciclo crea cada notificacion
    como "pendiente" y el trabajo periodico de relojes.sms_cola la envia, asi
    no se pierde si el contenedor se reinicia antes de enviarla.
    """
    ESTADO_PENDIENTE = "pendiente"
    ESTADO_ENVIADO = "enviado"
    ESTADO_OMITIDO = "omitido"
    ESTADO_ERROR = "error"
    ESTADOS = [
        (ESTADO_PENDIENTE, "Pendiente"),
        (ESTADO_ENVIADO, "Enviado"),
        (ESTADO_OMITIDO, "Omitido"),
        (ESTADO_ERROR, "Error"),
    ]

    ciclo = models.ForeignKey(
        CicloLectura, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="notificaciones_sms", verbose_name="Ciclo",
    )
    reloj_nombre = models.CharField(max_length=100, blank=True, verbose_name="Reloj")
    idper = models.CharField(max_length=20, blank=True, verbose_name="Legajo")
    nombre = models.CharField(max_length=150, blank=True, verbose_name="Nombre")
    telefono = models.CharField(max_length=20, blank=True, verbose_name="Teléfono")
    tipo_fichada = models.CharField(max_length=20, blank=True, verbose_name="Tipo de fichada")
    mensaje = models.TextField(blank=True, verbose_name="Mensaje")
    estado = models.CharField(max_length=10, choices=ESTADOS, verbose_name="Estado")
    detalle = models.TextField(blank=True, verbose_name="Detalle")
    timestamp = models.DateTimeField(default=timezone.now, verbose_name="Fecha/Hora")
    fichada_hora = models.DateTimeField(null=True, blank=True, verbose_name="Hora de la fichada")
    intentos = models.PositiveIntegerField(default=0, verbose_name="Intentos de envío")
    mensaje_id = models.CharField(max_length=64, blank=True, verbose_name="ID de mensaje httpSMS")

    class Meta:
        verbose_name = "Notificación SMS"
        verbose_name_plural = "Notificaciones SMS"
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["estado", "timestamp"])]

    def __str__(self):
        return f"[{self.timestamp.strftime('%d/%m/%Y %H:%M:%S')}] {self.idper or '—'} - {self.estado}"
