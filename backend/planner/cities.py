"""Offline city search, used when the online place search is down.

The data has every city in the US, Canada and Mexico with 15,000 people or more, largest
first. scripts/build_cities.py creates it.
"""

import json
import unicodedata
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).parent / "data" / "cities.json"


def _normalize(text: str) -> str:
    """Lower case, without accents or commas: "Québec, QC" becomes "quebec qc"."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(plain.casefold().replace(",", " ").split())


@lru_cache(maxsize=1)
def _load() -> list[tuple[tuple[str, str], dict]]:
    """Each city with its search texts: name + region ("denver colorado") and name + code ("denver co")."""
    return [
        (
            (_normalize(f"{name} {region}"), _normalize(f"{name} {code}")),
            {"label": f"{name}, {region}", "lat": lat, "lon": lon, "timezone": timezone},
        )
        for name, region, code, lat, lon, timezone in json.loads(DATA_FILE.read_text(encoding="utf-8"))
    ]


def search(query: str, limit: int) -> list[dict]:
    wanted = _normalize(query)
    if not wanted:
        return []
    return [place for texts, place in _load() if any(text.startswith(wanted) for text in texts)][:limit]
