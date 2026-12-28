"""Place search and time zones.

Photon finds cities and street addresses. When it is down, a built-in city list keeps
the app usable. Time zones come from an offline lookup.
"""

from functools import lru_cache
from zoneinfo import ZoneInfo

import timezonefinder
from django.conf import settings
from django.core.cache import cache

from . import cities, http
from .errors import UpstreamError

COUNTRIES = ("US", "CA", "MX")
CACHE_SECONDS = 24 * 60 * 60
MAX_RESULTS = 6
OUTAGE_KEY = "geocode:photon-down"
OUTAGE_SECONDS = 60  # don't make every keystroke wait for a service that is down


@lru_cache(maxsize=50_000)
def _zone_name(lat: float, lon: float) -> str:
    return timezonefinder.timezone_at(lat=lat, lng=lon) or "UTC"


def zone_at(lat: float, lon: float) -> ZoneInfo:
    return ZoneInfo(_zone_name(round(lat, 2), round(lon, 2)))


def search(query: str) -> dict:
    """``cities_only`` tells the browser that street addresses can't be found now."""
    if not cache.get(OUTAGE_KEY):
        try:
            return {"places": _photon(query), "cities_only": False}
        except UpstreamError:
            cache.set(OUTAGE_KEY, True, OUTAGE_SECONDS)
    return {"places": cities.search(query, MAX_RESULTS), "cities_only": True}


def _photon(query: str) -> list[dict]:
    key = f"geocode:{query.casefold().encode().hex()}"
    if (cached := cache.get(key)) is not None:
        return cached
    status, data = http.request_json(
        "GET",
        f"{settings.PHOTON_URL}/api",
        service="address search",
        timeout=3,
        retries=0,
        params={"q": query, "lang": "en", "limit": 12, "lat": 39.5, "lon": -98.35, "zoom": 4, "countrycode": COUNTRIES},
    )
    if status != 200:
        raise UpstreamError()
    places, seen = [], set()
    # Counties go last: "Pecos, Texas" is the city, not the middle of Pecos County.
    for feature in sorted(data["features"], key=lambda feature: feature["properties"].get("type") == "county"):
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
    cache.set(key, places, CACHE_SECONDS)
    return places


def _label(properties: dict) -> str:
    street = " ".join(filter(None, [properties.get("housenumber"), properties.get("street")]))
    name = properties.get("name")
    if name and properties.get("type") == "county":
        name += " (county)"
    parts = [name, street, properties.get("city"), properties.get("state")]
    if properties["countrycode"] != "US":
        parts.append(properties.get("country"))
    return ", ".join(dict.fromkeys(filter(None, parts)))
