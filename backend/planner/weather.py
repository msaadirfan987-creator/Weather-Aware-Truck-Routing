"""Hourly forecasts from Open-Meteo, for many places at once.

Places are snapped to a grid finer than or close to the forecast models' own grid.
Routes that share roads then share forecasts, and repeat requests come from the cache.
"""

import math
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from django.conf import settings
from django.core.cache import cache

from . import http
from .errors import UpstreamError

FORECAST_DAYS = 16  # Open-Meteo's limit, today included
VARIABLES = ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall")
CELLS_PER_REQUEST = 100
CACHE_SECONDS = 30 * 60
HOUR = timedelta(hours=1)

Cell = tuple[float, float]


@dataclass(frozen=True)
class Conditions:
    wind_mph: float
    gust_mph: float | None
    rain_in_hr: float
    snow_in_hr: float


@dataclass(frozen=True)
class HourlyForecast:
    """Values by hour from ``start``.

    ``wind`` is the wind at the start of the hour. ``gust``, ``rain`` and ``snow``
    describe the hour that begins then.
    """

    start: datetime
    wind: Sequence[float | None]
    gust: Sequence[float | None]
    rain: Sequence[float | None]
    snow: Sequence[float | None]

    def at(self, moment: datetime) -> Conditions | None:
        """Conditions at a moment, or None outside the forecast."""
        hours = (moment - self.start) / HOUR
        index = math.floor(hours)
        if not 0 <= index < len(self.wind):
            return None
        wind, rain, snow = self.wind[index], self.rain[index], self.snow[index]
        if wind is None or rain is None or snow is None:
            return None
        following = self.wind[index + 1] if index + 1 < len(self.wind) else None
        if following is not None:
            wind += (following - wind) * (hours - index)
        return Conditions(wind, self.gust[index], rain, snow)

    def window(self, start: datetime, hours: int) -> "HourlyForecast":
        """Exactly ``hours`` values from ``start``, padded with None."""
        offset = round((start - self.start) / HOUR)

        def cut(values: Sequence[float | None]) -> list[float | None]:
            return [values[i] if 0 <= i < len(values) else None for i in range(offset, offset + hours)]

        return HourlyForecast(start, cut(self.wind), cut(self.gust), cut(self.rain), cut(self.snow))


def last_forecast_day() -> date:
    return datetime.now(UTC).date() + timedelta(days=FORECAST_DAYS - 1)


def snap(lat: float, lon: float, size: float) -> Cell:
    return round(round(lat / size) * size, 4), round(round(lon / size) * size, 4)


def fetch(cells: Iterable[Cell], start: datetime, end: datetime) -> dict[Cell, HourlyForecast]:
    """Forecasts that cover ``start`` to ``end`` (UTC), cut at the forecast horizon."""
    first_day = start.date()
    # One extra hour, because precipitation is reported at the end of its hour.
    last_day = min((end + 2 * HOUR).date(), last_forecast_day())
    if first_day > last_day:
        raise UpstreamError("This departure is beyond the 16-day weather forecast.")

    keys = {f"weather:{cell[0]}:{cell[1]}:{first_day}:{last_day}": cell for cell in set(cells)}
    found = {keys[key]: value for key, value in cache.get_many(keys).items()}
    missing = sorted(cell for cell in keys.values() if cell not in found)
    batches = [missing[i : i + CELLS_PER_REQUEST] for i in range(0, len(missing), CELLS_PER_REQUEST)]
    if batches:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for batch in pool.map(lambda batch: _request(batch, first_day, last_day), batches):
                found.update(batch)
                cache.set_many(
                    {f"weather:{c[0]}:{c[1]}:{first_day}:{last_day}": f for c, f in batch.items()}, CACHE_SECONDS
                )
    return found


def _request(cells: list[Cell], first_day: date, last_day: date) -> dict[Cell, HourlyForecast]:
    status, data = http.request_json(
        "GET",
        f"{settings.OPEN_METEO_URL}/v1/forecast",
        service="weather",
        timeout=25,
        params={
            "latitude": ",".join(str(lat) for lat, _ in cells),
            "longitude": ",".join(str(lon) for _, lon in cells),
            "hourly": ",".join(VARIABLES),
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "GMT",
            "timeformat": "unixtime",
            "start_date": first_day.isoformat(),
            "end_date": last_day.isoformat(),
            **({"apikey": settings.OPEN_METEO_API_KEY} if settings.OPEN_METEO_API_KEY else {}),
        },
    )
    places = data if isinstance(data, list) else [data]
    if status != 200 or len(places) != len(cells):
        raise UpstreamError("The weather service could not give a forecast for this trip.")
    return {cell: parse_place(place) for cell, place in zip(cells, places)}


def parse_place(place: dict) -> HourlyForecast:
    hourly = place["hourly"]
    # Snow stays in inches only when the provider says so; its metric unit is cm.
    snow_factor = 1.0 if place.get("hourly_units", {}).get("snowfall") == "inch" else 1 / 2.54
    rain = [
        None if large is None and local is None else (large or 0.0) + (local or 0.0)
        for large, local in zip(hourly["rain"], hourly["showers"])
    ]
    snow = [None if value is None else value * snow_factor for value in hourly["snowfall"]]
    return HourlyForecast(
        start=datetime.fromtimestamp(hourly["time"][0], UTC),
        wind=hourly["wind_speed_10m"],
        gust=_from_hour_end(hourly["wind_gusts_10m"]),
        rain=_from_hour_end(rain),
        snow=_from_hour_end(snow),
    )


def _from_hour_end(values: list) -> list:
    """The provider stamps the sum of 14:00–15:00 as 15:00. Move it to 14:00."""
    return [*values[1:], None]
