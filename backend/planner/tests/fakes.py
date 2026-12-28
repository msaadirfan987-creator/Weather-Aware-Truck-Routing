"""In-memory stand-ins for the routing and weather APIs."""

from datetime import UTC, datetime, timedelta

import numpy as np


def encode_polyline6(points) -> str:
    out, previous = [], (0, 0)
    for lat, lon in points:
        current = (round(lat * 1e6), round(lon * 1e6))
        for value, before in zip(current, previous):
            delta = value - before
            delta = ~(delta << 1) if delta < 0 else delta << 1
            while delta >= 0x20:
                out.append(chr((0x20 | (delta & 0x1F)) + 63))
                delta >>= 5
            out.append(chr(delta + 63))
        previous = current
    return "".join(out)


def curved_line(origin, destination, bulge: float, count: int = 400):
    t = np.linspace(0, 1, count)
    lat = origin[0] + (destination[0] - origin[0]) * t + bulge * np.sin(np.pi * t)
    lon = origin[1] + (destination[1] - origin[1]) * t
    return np.column_stack([lat, lon])


def valhalla_trip(points, miles: float, hours: float, road: str = "I 80 West") -> dict:
    last = len(points) - 1
    return {
        "summary": {"length": miles, "time": hours * 3600},
        "legs": [
            {
                "shape": encode_polyline6(points),
                "maneuvers": [
                    {"begin_shape_index": 0, "end_shape_index": last, "length": miles, "time": hours * 3600,
                     "street_names": [road]},
                    {"begin_shape_index": last, "end_shape_index": last, "length": 0, "time": 0},
                ],
            }
        ],
    }  # fmt: skip


def open_meteo_place(first_day: str, last_day: str, wind=5.0, rain=0.0, snow=0.0) -> dict:
    """``wind``, ``rain`` and ``snow`` are numbers or functions of the hour index."""
    start = datetime.fromisoformat(first_day).replace(tzinfo=UTC)
    days = (datetime.fromisoformat(last_day).replace(tzinfo=UTC) - start).days + 1
    hours = range(days * 24)

    def series(value):
        return [value(hour) if callable(value) else value for hour in hours]

    return {
        "hourly_units": {"snowfall": "inch"},
        "hourly": {
            "time": [int((start + timedelta(hours=hour)).timestamp()) for hour in hours],
            "wind_speed_10m": series(wind),
            "wind_gusts_10m": series(wind),
            "rain": series(rain),
            "showers": series(0.0),
            "snowfall": series(snow),
        },
    }
