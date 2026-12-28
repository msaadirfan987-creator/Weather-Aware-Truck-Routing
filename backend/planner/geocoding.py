"""Place search (Photon) and time zones (offline lookup)."""

from functools import lru_cache
from zoneinfo import ZoneInfo

import timezonefinder
from django.conf import settings
from django.core.cache import cache

from . import http

COUNTRIES = ("US", "CA", "MX")
CACHE_SECONDS = 24 * 60 * 60
MAX_RESULTS = 6


@lru_cache(maxsize=50_000)
def _zone_name(lat: float, lon: float) -> str:
    return timezonefinder.timezone_at(lat=lat, lng=lon) or "UTC"


def zone_at(lat: float, lon: float) -> ZoneInfo:
    return ZoneInfo(_zone_name(round(lat, 2), round(lon, 2)))


def search(query: str) -> list[dict]:
    key = f"geocode:{query.casefold().encode().hex()}"
    if (cached := cache.get(key)) is not None:
        return cached
    status, data = http.request_json(
        "GET",
        f"{settings.PHOTON_URL}/api",
        service="address search",
        timeout=8,
        params={"q": query, "lang": "en", "limit": 12, "lat": 39.5, "lon": -98.35, "zoom": 4, "countrycode": COUNTRIES},
    )
    features = data.get("features", []) if status == 200 else []
    places, seen = [], set()
    for feature in features:
        properties = feature["properties"]
        # Checked here too, in case a server ignores the countrycode parameter.
        if properties.get("countrycode") not in COUNTRIES:
            continue
        lon, lat = feature["geometry"]["coordinates"]
        label = _label(properties)
        if label not in seen:
            seen.add(label)
            places.append(
                {"label": label, "lat": round(lat, 5), "lon": round(lon, 5), "timezone": zone_at(lat, lon).key}
            )
    places = places[:MAX_RESULTS]
    if status == 200:
        cache.set(key, places, CACHE_SECONDS)
    return places


def _label(properties: dict) -> str:
    street = " ".join(filter(None, [properties.get("housenumber"), properties.get("street")]))
    parts = [properties.get("name"), street, properties.get("city"), properties.get("state")]
    if properties["countrycode"] != "US":
        parts.append(properties.get("country"))
    return ", ".join(dict.fromkeys(filter(None, parts)))
