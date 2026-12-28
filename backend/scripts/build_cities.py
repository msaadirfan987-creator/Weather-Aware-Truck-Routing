"""Rebuild planner/data/cities.json from GeoNames data.

Run once in a while: pip install geonamescache && python scripts/build_cities.py
The package is not a runtime dependency, because it is 180 MB for a 0.4 MB result.
"""

import json
from pathlib import Path

import geonamescache

COUNTRIES = ("US", "CA", "MX")
OUTPUT = Path(__file__).resolve().parent.parent / "planner" / "data" / "cities.json"

data = geonamescache.GeonamesCache(min_city_population=15_000)
states = data.get_us_states()
country_names = {code: country["name"] for code, country in data.get_countries().items()}

rows = []
for city in sorted(data.get_cities().values(), key=lambda city: -city["population"]):
    country = city["countrycode"]
    if country not in COUNTRIES:
        continue
    code = city["admin1code"] if country == "US" else country
    # US places are named by state, others by country ("CA" means Canada there).
    region = states[code]["name"] if country == "US" and code in states else country_names[country]
    position = round(city["latitude"], 5), round(city["longitude"], 5)
    rows.append([city["name"], region, code, *position, city["timezone"]])

lines = ",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows)
OUTPUT.write_text(f"[\n{lines}\n]\n", encoding="utf-8")
print(f"{len(rows)} cities")
