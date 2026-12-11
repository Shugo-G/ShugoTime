import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-shugo-clock-change-in-production")

DEBUG = os.environ.get("DJANGO_DEBUG", "true").lower() == "true"

ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "corsheaders",
    "relojes",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Base de datos de la aplicacion (SQLite)
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": Path(os.environ.get("SQLITE_PATH", str(BASE_DIR / "db.sqlite3"))),
    }
}

# Configuracion de la base de datos donde se insertan las fichadas
# (el PostgreSQL existente del sistema de personal)
FICHADAS_DB = {
    "host":     os.environ.get("FICHADAS_DB_HOST",     "192.168.0.150"),
    "port":     int(os.environ.get("FICHADAS_DB_PORT", "6003")),
    "dbname":   os.environ.get("FICHADAS_DB_NAME",     "postgres"),
    "user":     os.environ.get("FICHADAS_DB_USER",     "postgres"),
    "password": os.environ.get("FICHADAS_DB_PASSWORD", "postgres"),
    "options":  os.environ.get("FICHADAS_DB_OPTIONS",  "-c search_path=public"),
}

# Directorio donde se guardan los archivos de fichadas (backup txt)
FICHADAS_DIR = Path(os.environ.get("FICHADAS_DIR", str(BASE_DIR / "fichadas")))

# Auditoria de acciones de usuarios (por defecto junto a la base SQLite, en data/)
AUDITORIA_LOG = Path(os.environ.get(
    "AUDITORIA_LOG", str(Path(DATABASES["default"]["NAME"]).parent / "auditoria.log")
))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "auditoria": {"format": "%(asctime)s | %(message)s", "datefmt": "%Y-%m-%d %H:%M:%S"},
    },
    "handlers": {
        "auditoria": {
            "class": "logging.FileHandler",
            "filename": str(AUDITORIA_LOG),
            "formatter": "auditoria",
            "encoding": "utf-8",
            "delay": True,  # no crear el archivo hasta la primera accion (ej. en collectstatic)
        },
    },
    "loggers": {
        "auditoria": {"handlers": ["auditoria"], "level": "INFO", "propagate": False},
    },
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "es-ar"
TIME_ZONE = "America/Argentina/Buenos_Aires"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
WHITENOISE_USE_FINDERS = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    # Por defecto solo administradores; las vistas de RRHH y las publicas lo sobreescriben
    "DEFAULT_PERMISSION_CLASSES": [
        "relojes.permissions.EsAdministrador",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 100,
}

CORS_ALLOW_ALL_ORIGINS = True

# Login contra los usuarios del sistema de personal (roles administrador y
# recursos-humanos); los usuarios locales de Django quedan como acceso de emergencia.
AUTHENTICATION_BACKENDS = [
    "relojes.auth.PersonalBackend",
    "django.contrib.auth.backends.ModelBackend",
]

# Wasapi (notificaciones WhatsApp) -- desconectado, se usa httpSMS en su lugar
WASAPI_API_KEY = os.environ.get("WASAPI_API_KEY", "")
WASAPI_FROM_ID = os.environ.get("WASAPI_FROM_ID", "")  # ID de línea; si vacío se auto-descubre

# Proveedor de SMS para las notificaciones por fichada: "smsgate" (celular de
# la red con SMS Gateway for Android en modo Local server) o "httpsms".
SMS_PROVEEDOR = os.environ.get("SMS_PROVEEDOR", "smsgate").strip().lower()

# SMSGate (https://sms-gate.app): direccion, usuario y contrasena que muestra la
# app en la tarjeta "Local server".
SMSGATE_URL = os.environ.get("SMSGATE_URL", "")          # ej. http://192.168.85.138:8080
SMSGATE_USUARIO = os.environ.get("SMSGATE_USUARIO", "")
SMSGATE_PASSWORD = os.environ.get("SMSGATE_PASSWORD", "")

# httpSMS (https://httpsms.com) -- limite de 200 SMS por mes en el plan usado
HTTPSMS_API_KEY = os.environ.get("HTTPSMS_API_KEY", "")
HTTPSMS_FROM = os.environ.get("HTTPSMS_FROM", "")

# Cola de SMS (relojes/sms_cola.py)
SMS_COLA_INTERVALO_SEG = int(os.environ.get("SMS_COLA_INTERVALO_SEG", "30"))     # cada cuanto se procesa
SMS_MAX_INTENTOS = int(os.environ.get("SMS_MAX_INTENTOS", "5"))                  # ante errores 5xx (sin conexion no consume intentos)
