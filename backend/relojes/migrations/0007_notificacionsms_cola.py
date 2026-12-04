from django.db import migrations, models

# Motivos que antes se registraban como "error" pero en realidad son casos en
# los que no correspondia enviar: pasan al nuevo estado "omitido".
_MOTIVOS_OMITIDOS = [
    "El legajo no tiene registro en persons_data",
    "Notificaciones por SMS desactivadas para este agente",
]


def _errores_a_omitidos(apps, schema_editor):
    NotificacionSms = apps.get_model("relojes", "NotificacionSms")
    for motivo in _MOTIVOS_OMITIDOS:
        NotificacionSms.objects.filter(estado="error", detalle__startswith=motivo).update(estado="omitido")
    # El id de httpSMS de los enviados estaba solo en el detalle ("id=<uuid>")
    for n in NotificacionSms.objects.filter(estado="enviado", detalle__startswith="id="):
        n.mensaje_id = n.detalle[3:][:64]
        n.save(update_fields=["mensaje_id"])


def _omitidos_a_errores(apps, schema_editor):
    NotificacionSms = apps.get_model("relojes", "NotificacionSms")
    NotificacionSms.objects.filter(estado="omitido").update(estado="error")


class Migration(migrations.Migration):

    dependencies = [
        ("relojes", "0006_reloj_notificar_sms"),
    ]

    operations = [
        migrations.AlterField(
            model_name="notificacionsms",
            name="estado",
            field=models.CharField(
                choices=[("pendiente", "Pendiente"), ("enviado", "Enviado"),
                         ("omitido", "Omitido"), ("error", "Error")],
                max_length=10, verbose_name="Estado",
            ),
        ),
        migrations.AddField(
            model_name="notificacionsms",
            name="fichada_hora",
            field=models.DateTimeField(blank=True, null=True, verbose_name="Hora de la fichada"),
        ),
        migrations.AddField(
            model_name="notificacionsms",
            name="intentos",
            field=models.PositiveIntegerField(default=0, verbose_name="Intentos de envío"),
        ),
        migrations.AddField(
            model_name="notificacionsms",
            name="mensaje_id",
            field=models.CharField(blank=True, max_length=64, verbose_name="ID de mensaje httpSMS"),
        ),
        migrations.AddIndex(
            model_name="notificacionsms",
            index=models.Index(fields=["estado", "timestamp"], name="relojes_not_estado_a49cd3_idx"),
        ),
        migrations.RunPython(_errores_a_omitidos, _omitidos_a_errores),
    ]
