import psycopg2
from django.conf import settings


def conectar_personal():
    """Conexion a la base PostgreSQL del sistema de personal."""
    db_conf = settings.FICHADAS_DB
    return psycopg2.connect(
        host=db_conf["host"], port=db_conf["port"],
        dbname=db_conf["dbname"], user=db_conf["user"],
        password=db_conf["password"], options=db_conf.get("options", ""),
        connect_timeout=10,
    )
