"""Django settings. Everything deployment-specific comes from environment variables."""

import os
from pathlib import Path

from django.core.management.utils import get_random_secret_key
from django.utils.csp import CSP

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = Path(os.environ.get("FRONTEND_DIST", BASE_DIR.parent / "frontend" / "dist"))


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# --- Core -------------------------------------------------------------------
# Secure by default: DEBUG must be switched on explicitly for development.
DEBUG = env_bool("DJANGO_DEBUG")
# Nothing in this app is signed (no sessions, cookies or tokens), so a random key per
# process is safe. Set DJANGO_SECRET_KEY if you add a feature that signs data.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or get_random_secret_key()

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
if render_host := os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(render_host)
ON_VERCEL = env_bool("VERCEL")
if ON_VERCEL:
    ALLOWED_HOSTS.append(".vercel.app")
    if vercel_host := os.environ.get("VERCEL_PROJECT_PRODUCTION_URL"):  # a custom domain, if there is one
        ALLOWED_HOSTS.append(vercel_host)

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
INSTALLED_APPS = ["rest_framework", "planner"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES: list[dict] = []
USE_TZ = True
TIME_ZONE = "UTC"
APPEND_SLASH = False

# The app stores nothing about its users, so it has no database, sessions or cookies.
DATABASES: dict = {}

# --- The built React app, served by WhiteNoise at "/" ----------------------------
STATIC_URL = "static/"  # required by Django; this project has no Django static files
WHITENOISE_ROOT = FRONTEND_DIST if FRONTEND_DIST.is_dir() else None
WHITENOISE_INDEX_FILE = True
WHITENOISE_USE_FINDERS = False
WHITENOISE_ALLOW_ALL_ORIGINS = False


def WHITENOISE_IMMUTABLE_FILE_TEST(path: str, url: str) -> bool:  # noqa: N802 (name set by WhiteNoise)
    """Vite puts a content hash in every file name under /assets/."""
    return url.startswith("/assets/")


# --- Cache: weather, routes, geocoding and rate-limit counters ----------------
if redis_url := os.environ.get("REDIS_URL"):
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": redis_url}}
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "OPTIONS": {"MAX_ENTRIES": 20_000},
        }
    }

# --- API ----------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "planner.errors.exception_handler",
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"plan": "12/min", "heatmap": "20/min", "geocode": "90/min"},
    # Number of trusted reverse proxies. Without it a client could dodge the rate
    # limit by inventing X-Forwarded-For values.
    "NUM_PROXIES": int(os.environ.get("TRUSTED_PROXIES", "1" if ON_VERCEL else "0")),
}
DATA_UPLOAD_MAX_MEMORY_SIZE = 128 * 1024

# --- Security headers -----------------------------------------------------------
# On Vercel these cover the API, and vercel.json sets the same ones for the web app.
MAP_TILES_ORIGIN = "https://tiles.openfreemap.org"
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    # MapLibre positions markers and popups with inline style attributes.
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    "img-src": [CSP.SELF, "data:", "blob:", MAP_TILES_ORIGIN],
    "font-src": [CSP.SELF, "data:"],
    "connect-src": [CSP.SELF, MAP_TILES_ORIGIN],
    "worker-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if env_bool("BEHIND_HTTPS_PROXY") else None
SECURE_SSL_REDIRECT = env_bool("BEHIND_HTTPS_PROXY")
SECURE_REDIRECT_EXEMPT = [r"^api/health$"]
SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30 if SECURE_SSL_REDIRECT else 0

# --- Upstream services (no keys needed) ----------------------------------------------
VALHALLA_URL = os.environ.get("VALHALLA_URL", "https://valhalla1.openstreetmap.de")
OSRM_URL = os.environ.get("OSRM_URL", "https://router.project-osrm.org")
OPEN_METEO_URL = os.environ.get("OPEN_METEO_URL", "https://api.open-meteo.com")
# Only for a paid plan, together with OPEN_METEO_URL=https://customer-api.open-meteo.com
OPEN_METEO_API_KEY = os.environ.get("OPEN_METEO_API_KEY", "")
PHOTON_URL = os.environ.get("PHOTON_URL", "https://photon.komoot.io")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"planner": {"handlers": ["console"], "level": "INFO"}},
}
