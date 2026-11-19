import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("TMS_DATA_DIR", BASE_DIR / "data"))
DATA.mkdir(parents=True, exist_ok=True)
SECRET_KEY = os.environ["TMS_SECRET_KEY"]
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]
HOSTED_DOMAIN = os.getenv("TMS_HOST", "").strip().lower()
if HOSTED_DOMAIN:
    ALLOWED_HOSTS.append(HOSTED_DOMAIN)
    CSRF_TRUSTED_ORIGINS = [f"https://{HOSTED_DOMAIN}"]
ROOT_URLCONF = "tms.urls"
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "django.contrib.messages", "django_otp", "fleet"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "fleet.security.AccessGate",
    "fleet.navigation.RememberActivePage",
]
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [BASE_DIR / "templates"], "APP_DIRS": True, "OPTIONS": {"context_processors": ["django.template.context_processors.request", "django.contrib.messages.context_processors.messages","fleet.branding.branding"]}}]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": DATA / "fleet.sqlite3", "OPTIONS": {"transaction_mode": "IMMEDIATE"}}}
TIME_ZONE = "Asia/Karachi"
USE_TZ = True
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = os.getenv("TMS_HTTPS") == "1"
SESSION_COOKIE_HTTPONLY = True
FILE_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
MEDIA_ROOT = DATA / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher", "django.contrib.auth.hashers.PBKDF2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [{"NAME": "fleet.security.PasswordPolicy"}]
LOGIN_URL = "/login/"
FORMAT_MODULE_PATH = "tms.formats"
DISPLAY_DATE_FORMAT = "%d/%b/%Y"
FORM_RENDERER = "django.forms.renderers.TemplatesSetting" 
INSTALLED_APPS += ["django.forms"]


