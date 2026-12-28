"""Hourly weather on a regular grid around the routes, for the 0–48 h heatmap."""

from collections.abc import Sequence
from datetime import datetime, timedelta

import numpy as np

from . import weather
from .geometry import MILES_PER_DEGREE, distance_to_path, simplify_indices
from .risk import RAIN_BREAKS, SNOW_BREAKS, wind_breaks

HOURS = 48
MAX_NODES = 140
GRID_SIZES = (0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.65, 0.8, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0)  # degrees


def corridor_radius(path_miles: float) -> float:
    """Half the corridor width in miles: 12 on short trips, up to 60 on long ones."""
    return float(np.clip(path_miles * 0.06, 12, 60))


def build_heatmap(paths: Sequence[Sequence[Sequence[float]]], start: datetime, load_lb: float) -> dict:
    """``paths`` are [lon, lat] lines, ``start`` is the departure time."""
    lines = [np.array(path, dtype=float)[:, ::-1] for path in paths]
    lines = [line[simplify_indices(line, 1.0)] for line in lines]
    longest = max(float(np.hypot(*_span_miles(line))) for line in lines)
    radius = corridor_radius(longest)
    size, nodes = corridor_nodes(lines, radius)

    # Two extra hours: one because the departure is rarely on the hour, and one so that
    # the last slider position can still be interpolated.
    first_hour = start.astimezone(weather.UTC).replace(minute=0, second=0, microsecond=0)
    count = HOURS + 2
    forecasts = weather.fetch(nodes, first_hour, first_hour + timedelta(hours=count))
    windows = [forecasts[node].window(first_hour, count) for node in nodes]

    return {
        "first_hour": first_hour.isoformat(),
        "hours": count,
        "grid_degrees": size,
        "radius_miles": round(radius, 1),
        "nodes": [[lon, lat] for lat, lon in nodes],
        # One row per node, one column per hour.
        "wind": [_rounded(window.wind, 1) for window in windows],
        "rain": [_rounded(window.rain, 3) for window in windows],
        "snow": [_rounded(window.snow, 2) for window in windows],
        # Lower bounds of Moderate, High, Severe, No Travel. Wind includes the load rules.
        "breaks": {"wind": wind_breaks(load_lb), "rain": RAIN_BREAKS, "snow": SNOW_BREAKS},
    }


def _span_miles(line: np.ndarray) -> np.ndarray:
    span = np.ptp(line, axis=0) * MILES_PER_DEGREE
    span[1] *= np.cos(np.radians(line[:, 0].mean()))
    return span


def corridor_nodes(lines: Sequence[np.ndarray], radius: float) -> tuple[float, list[weather.Cell]]:
    """The finest grid whose nodes in the corridor fit the budget."""
    for size in GRID_SIZES:
        nodes = _nodes_near(lines, size, radius)
        if len(nodes) <= MAX_NODES:
            break
    return size, nodes[:MAX_NODES]


def _nodes_near(lines: Sequence[np.ndarray], size: float, radius: float) -> list[weather.Cell]:
    # Nodes just outside the corridor are needed to interpolate up to its edge.
    reach = radius + size * MILES_PER_DEGREE * 0.6
    points = np.concatenate(lines)
    pad_lat = reach / MILES_PER_DEGREE
    pad_lon = pad_lat / np.cos(np.radians(np.abs(points[:, 0]).max()))
    lats, lons = (
        np.arange(np.floor((axis.min() - pad) / size), np.ceil((axis.max() + pad) / size) + 1)
        for axis, pad in ((points[:, 0], pad_lat), (points[:, 1], pad_lon))
    )
    if len(lats) * len(lons) > 40_000:  # far beyond the budget; skip the distance test
        return [(0.0, 0.0)] * (MAX_NODES + 1)
    grid = np.stack(np.meshgrid(lats * size, lons * size, indexing="ij"), axis=-1).reshape(-1, 2)
    distance = np.min([distance_to_path(grid, line) for line in lines], axis=0)
    return [weather.snap(lat, lon, size) for lat, lon in grid[distance <= reach].tolist()]


def _rounded(values: Sequence[float | None], digits: int) -> list[float | None]:
    return [None if value is None else round(value, digits) for value in values]
