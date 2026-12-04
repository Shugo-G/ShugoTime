from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("relojes", "0005_notificacionsms_nombre"),
    ]

    operations = [
        migrations.AddField(
            model_name="reloj",
            name="notificar_sms",
            field=models.BooleanField(
                default=True,
                help_text="Enviar SMS a los agentes que fichan en este reloj",
                verbose_name="Notificar por SMS",
            ),
        ),
    ]
