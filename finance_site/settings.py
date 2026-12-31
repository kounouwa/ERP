import json
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE = BASE_DIR / "instance"


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


mysql_config = Path(os.environ.get("ERP_MYSQL_CONFIG") or INSTANCE / "django-mysql.json")
use_sqlite = os.environ.get("ERP_DJANGO_DB") == "sqlite"
local_db = (
    json.loads(mysql_config.read_text(encoding="utf-8-sig"))
    if not use_sqlite and mysql_config.is_file()
    else {}
)
DEBUG = os.environ.get("DJANGO_DEBUG") == "1"
ERP_ENVIRONMENT = (os.environ.get("ERP_ENVIRONMENT") or "production").strip().lower()
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or local_db.get("secret_key") or get_random_secret_key()
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
ERP_FRONTEND_URL = os.environ.get("ERP_FRONTEND_URL") or "http://127.0.0.1:5173/"
ERP_LAN_MODE = os.environ.get("ERP_LAN_MODE") == "1"
# Shared cache so login/password/contact throttles count across multiple worker processes.
if env_bool("ERP_DB_CACHE"):
    CACHES = {"default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": os.environ.get("ERP_CACHE_TABLE", "erp_cache_table"),
    }}
CSRF_TRUSTED_ORIGINS = [
    origin.strip() for origin in os.environ.get("DJANGO_CSRF_ORIGINS", "").split(",")
    if origin.strip()
]
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "contacts",
    "operations.apps.OperationsConfig", "delivery.apps.DeliveryConfig",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "finance_site.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
AUTH_PASSWORD_VALIDATORS = [{"NAME": f"django.contrib.auth.password_validation.{name}"} for name in (
    "UserAttributeSimilarityValidator", "MinimumLengthValidator", "CommonPasswordValidator",
    "NumericPasswordValidator",
)]
LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = Path(os.environ.get("DJANGO_STATIC_ROOT") or BASE_DIR / "staticfiles")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
DATA_UPLOAD_MAX_MEMORY_SIZE = 32 * 1024
COOKIE_NAMESPACE = os.environ.get("ERP_COOKIE_NAMESPACE", "finance")
SESSION_COOKIE_NAME = f"{COOKIE_NAMESPACE}_admin_session"
CSRF_COOKIE_NAME = f"{COOKIE_NAMESPACE}_csrf"

# 生产 TLS 终结点（Nginx/负载均衡）配置后启用以下环境变量，不要在全站 HTTP 时提前开启重定向。
if env_bool("ERP_BEHIND_TLS_PROXY"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT")
SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE")
CSRF_COOKIE_SECURE = env_bool("DJANGO_CSRF_COOKIE_SECURE")
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = os.environ.get("DJANGO_SESSION_COOKIE_SAMESITE", "Lax")
CSRF_COOKIE_SAMESITE = os.environ.get("DJANGO_CSRF_COOKIE_SAMESITE", "Lax")
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_SECURE_HSTS_SECONDS", "0"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS")
SECURE_HSTS_PRELOAD = env_bool("DJANGO_SECURE_HSTS_PRELOAD")
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

if use_sqlite:
    INSTANCE.mkdir(exist_ok=True)
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3",
                             "NAME": os.environ.get("ERP_SQLITE_PATH", INSTANCE / "django-dev.sqlite3")}}
else:
    password = os.environ.get("ERP_MYSQL_PASSWORD", local_db.get("password"))
    if not password:
        raise ImproperlyConfigured("Configure ERP_MYSQL_PASSWORD or instance/django-mysql.json.")
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.environ.get("ERP_MYSQL_DATABASE", "erp_contacts"),
        "USER": os.environ.get("ERP_MYSQL_USER", "erp_app"),
        "PASSWORD": password,
        "HOST": os.environ.get("ERP_MYSQL_HOST", "127.0.0.1"),
        "PORT": os.environ.get("ERP_MYSQL_PORT", str(local_db.get("port", 3306))),
        "OPTIONS": {"charset": "utf8mb4", "init_command": "SET sql_mode='STRICT_TRANS_TABLES'"},
    }}
