"""Offline city search, used when the online place search is down."""

import unicodedata
from functools import lru_cache

import geonamescache

MIN_POPULATION = 15_000


def _normalize(text: str) -> str:
    """Lower case, without accents or commas: "Québec, QC" becomes "quebec qc"."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(plain.casefold().replace(",", " ").split())


@lru_cache(maxsize=1)
def _load(countries: tuple[str, ...]) -> list[tuple[str, str, dict]]:
    """(search text by state name, search text by state code, place), largest city first."""
    data = geonamescache.GeonamesCache(min_city_population=MIN_POPULATION)
    states = data.get_us_states()
    country_names = {code: country["name"] for code, country in data.get_countries().items()}
    cities = [city for city in data.get_cities().values() if city["countrycode"] in countries]
    rows = []
    for city in sorted(cities, key=lambda city: -city["population"]):
        country = city["countrycode"]
        code = city["admin1code"] if country == "US" else country
        # US places are named by state, others by country ("CA" means Canada there).
        region = states[code]["name"] if country == "US" and code in states else country_names[country]
        label = f"{city['name']}, {region}"
        place = {
            "label": label,
            "lat": round(city["latitude"], 5),
            "lon": round(city["longitude"], 5),
            "timezone": city["timezone"],
        }
        rows.append((_normalize(label), _normalize(f"{city['name']} {code}"), place))
    return rows


def search(query: str, countries: tuple[str, ...], limit: int) -> list[dict]:
    wanted = _normalize(query)
    matches = (place for by_name, by_code, place in _load(countries) if _starts(by_name, by_code, wanted))
    return [place for place, _ in zip(matches, range(limit))]


def _starts(by_name: str, by_code: str, wanted: str) -> bool:
    return bool(wanted) and (by_name.startswith(wanted) or by_code.startswith(wanted))
