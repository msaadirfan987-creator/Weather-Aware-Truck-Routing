"""Route options from Valhalla's truck profile, with OSRM as a fallback.

Public routers often return fewer than three alternatives on long trips. We then ask
for routes through a point left or right of the trip's middle, and keep those that
are really different from the routes we already have.
"""

import logging
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np
from django.conf import settings
from django.core.cache import cache

from . import http
from .errors import RouteNotFound, UpstreamError
from .geometry import EARTH_RADIUS_MILES, Track, cumulative_miles, decode_polyline6, distance_to_path

logger = logging.getLogger(__name__)

ROUTE_COUNT = 3
KM_PER_MILE = 1.609344
TONNES_PER_LB = 0.000453592
EMPTY_TRUCK_LB = 33_000  # typical tractor with an empty 53 ft trailer
CAR_TO_TRUCK_TIME = 1.12  # OSRM only knows cars; trucks take longer

DUPLICATE_SHARE = 0.85  # a route that shares more road than this is not an option
DUPLICATE_DISTANCE_MILES = 1.5
MAX_BACKTRACK_MILES = 6  # both directions together, so a 3-mile spur is still accepted
MAX_DETOUR_FACTOR = 1.75  # relative to the fastest route
DETOUR_OFFSETS = (0.15, -0.15, 0.28, -0.28)  # share of the trip distance, right/left
MAX_OFFSET_MILES = 180
CACHE_SECONDS = 60 * 60

# Valhalla error codes for "these places can't be connected", as opposed to an outage.
VALHALLA_NO_ROUTE_CODES = {170, 171, 441, 442, 443}

LatLon = tuple[float, float]


@dataclass(frozen=True)
class RouteOption:
    track: Track
    name: str


@dataclass(frozen=True)
class RouteSet:
    routes: list[RouteOption]
    provider: str
    truck_profile: bool


def find_routes(origin: LatLon, destination: LatLon, load_lb: float) -> RouteSet:
    """Return up to three distinct routes, fastest first."""
    key = "routes:" + ":".join(str(part) for part in (*origin, *destination, round(load_lb)))
    if cached := cache.get(key):
        return cached
    try:
        found = _collect(_valhalla, origin, destination, load_lb)
        result = RouteSet(found, "Valhalla", truck_profile=True)
    except UpstreamError:
        logger.warning("Valhalla unavailable, falling back to OSRM")
        found = _collect(_osrm, origin, destination, load_lb)
        result = RouteSet(found, "OSRM", truck_profile=False)
    if len(found) == ROUTE_COUNT:
        cache.set(key, result, CACHE_SECONDS)
    return result


def _collect(provider, origin: LatLon, destination: LatLon, load_lb: float) -> list[RouteOption]:
    routes: list[RouteOption] = []
    for candidate in provider(origin, destination, load_lb):
        _add_if_distinct(routes, candidate)
    if not routes:
        raise RouteNotFound()
    for offset in DETOUR_OFFSETS:
        if len(routes) >= ROUTE_COUNT:
            break
        via = detour_point(routes[0].track, offset)
        try:
            for candidate in provider(origin, destination, load_lb, via):
                _add_if_distinct(routes, candidate)
        except (RouteNotFound, UpstreamError):
            continue  # an extra option is optional; the trip itself is already routed
    return sorted(routes[:ROUTE_COUNT], key=lambda route: route.track.total_seconds)


def _add_if_distinct(routes: list[RouteOption], candidate: RouteOption) -> None:
    if routes:
        fastest = min(route.track.total_seconds for route in routes)
        if candidate.track.total_seconds > fastest * MAX_DETOUR_FACTOR:
            return
        if any(shared_share(candidate.track, route.track) > DUPLICATE_SHARE for route in routes):
            return
        if backtrack_miles(candidate.track) > MAX_BACKTRACK_MILES:
            return
    routes.append(candidate)


def shared_share(candidate: Track, other: Track) -> float:
    """Share of the candidate that runs along the other route."""
    samples, _ = candidate.at_miles(np.linspace(0, candidate.total_miles, 80))
    near = distance_to_path(samples, other.simplified(0.3).points) < DUPLICATE_DISTANCE_MILES
    return float(near.mean())


def backtrack_miles(track: Track) -> float:
    """Miles driven on a road that the same route also uses at another time.

    A detour point on a side road can send the truck out and back on the same highway.
    Such a route is legal to drive, but nobody would choose it.
    """
    step = max(0.5, track.total_miles / 2000)
    miles = np.arange(0, track.total_miles, step)
    points, _ = track.at_miles(miles)
    lat, lon = np.radians(points).T
    x, y = lon * np.cos(lat.mean()) * EARTH_RADIUS_MILES, lat * EARTH_RADIUS_MILES
    near = (x[:, None] - x) ** 2 + (y[:, None] - y) ** 2 < (0.6 * step) ** 2
    later = np.abs(miles[:, None] - miles) > 3 * step
    return float((near & later).any(axis=1).sum() * step)


def detour_point(track: Track, offset: float) -> LatLon:
    """A point beside the middle of the route, at a right angle to the trip direction."""
    start, end = track.points[0], track.points[-1]
    middle, _ = track.at_miles([track.total_miles / 2])
    lat, lon = middle[0]
    lon_scale = np.cos(np.radians(lat))
    north, east = end[0] - start[0], (end[1] - start[1]) * lon_scale
    length = float(np.hypot(north, east))
    if length == 0:
        return float(lat), float(lon)
    distance = np.clip(offset * length, -MAX_OFFSET_MILES / 69, MAX_OFFSET_MILES / 69)
    return (
        float(lat - east / length * distance),
        float(lon + north / length * distance / lon_scale),
    )


# --- Valhalla -----------------------------------------------------------------


def _valhalla(origin: LatLon, destination: LatLon, load_lb: float, via: LatLon | None = None) -> list[RouteOption]:
    locations = [{"lat": origin[0], "lon": origin[1]}, {"lat": destination[0], "lon": destination[1]}]
    # No "top_speed": Valhalla also uses it to avoid faster roads, so a 65 mph limit
    # moves the truck from the interstates to slower US highways.
    body = {
        "locations": locations,
        "costing": "truck",
        "costing_options": {"truck": {"weight": round((load_lb + EMPTY_TRUCK_LB) * TONNES_PER_LB, 2)}},
        "units": "miles",
    }
    if via:
        # "through" forbids a U-turn at the point, and the filter snaps it to a main road.
        locations.insert(
            1,
            {
                "lat": via[0],
                "lon": via[1],
                "type": "through",
                "search_cutoff": 60_000,
                "search_filter": {"min_road_class": "primary"},
            },
        )
    else:
        body["alternates"] = ROUTE_COUNT - 1

    status, data = http.request_json(
        "POST", f"{settings.VALHALLA_URL}/route", service="routing", timeout=40, retries=0, json=body
    )
    if status != 200:
        code = data.get("error_code") if isinstance(data, dict) else None
        if code in VALHALLA_NO_ROUTE_CODES:
            raise RouteNotFound()
        logger.warning("Valhalla rejected the request: status %s, code %s", status, code)
        raise UpstreamError("The routing service could not plan this trip.")
    trips = [data["trip"], *(alternate["trip"] for alternate in data.get("alternates", []))]
    return [_parse_valhalla_trip(trip) for trip in trips]


def _parse_valhalla_trip(trip: dict) -> RouteOption:
    points, seconds, road_miles = [], [], Counter()
    elapsed = 0.0
    for leg in trip["legs"]:
        shape = decode_polyline6(leg["shape"])
        miles = cumulative_miles(shape)
        leg_seconds = np.zeros(len(shape))
        for maneuver in leg["maneuvers"]:
            first, last = maneuver["begin_shape_index"], maneuver["end_shape_index"]
            road_miles.update({name: maneuver["length"] for name in maneuver.get("street_names", [])})
            if last > first:
                # Constant speed inside a maneuver, so slow city parts and fast highway
                # parts each keep their own speed.
                span = miles[last] - miles[first]
                share = (miles[first : last + 1] - miles[first]) / span if span else np.linspace(0, 1, last - first + 1)
                leg_seconds[first : last + 1] = elapsed + share * maneuver["time"]
            elapsed += maneuver["time"]
        leg_seconds = np.maximum.accumulate(leg_seconds)
        points.append(shape)
        seconds.append(leg_seconds)
    summary = trip["summary"]
    track = _build_track(np.concatenate(points), np.concatenate(seconds), summary["length"], summary["time"])
    return RouteOption(track, _describe(road_miles))


# --- OSRM (fallback) --------------------------------------------------------------


def _osrm(origin: LatLon, destination: LatLon, load_lb: float, via: LatLon | None = None) -> list[RouteOption]:
    stops = [origin, *([via] if via else []), destination]
    path = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in stops)
    params = {
        "overview": "full",
        "geometries": "polyline6",
        "annotations": "duration",
        "steps": "true",
        "continue_straight": "true",
    }
    if not via:
        params["alternatives"] = ROUTE_COUNT
    status, data = http.request_json(
        "GET", f"{settings.OSRM_URL}/route/v1/driving/{path}", service="routing", timeout=40, params=params
    )
    if status != 200 or data.get("code") != "Ok":
        if data.get("code") in {"NoRoute", "NoSegment"}:
            raise RouteNotFound()
        raise UpstreamError("The routing service could not plan this trip.")
    return [_parse_osrm_route(route) for route in data["routes"]]


def _parse_osrm_route(route: dict) -> RouteOption:
    points = decode_polyline6(route["geometry"])
    durations = np.concatenate([leg["annotation"]["duration"] for leg in route["legs"]])
    seconds = np.concatenate([[0.0], np.cumsum(durations)])
    if len(seconds) != len(points):  # simplified geometry: spread the time by distance
        miles = cumulative_miles(points)
        seconds = miles / miles[-1] if miles[-1] else np.linspace(0, 1, len(points))
    road_miles = Counter()
    for leg in route["legs"]:
        for step in leg["steps"]:
            if name := step.get("ref") or step.get("name"):
                road_miles[name.split(";")[0]] += step["distance"]
    track = _build_track(points, seconds, route["distance"] / 1000 / KM_PER_MILE, route["duration"] * CAR_TO_TRUCK_TIME)
    return RouteOption(track, _describe(road_miles))


# --- Shared ---------------------------------------------------------------------


def _build_track(points: np.ndarray, seconds: np.ndarray, total_miles: float, total_seconds: float) -> Track:
    """Scale the per-vertex values so that they end exactly at the router's own totals."""
    miles = cumulative_miles(points)
    if miles[-1] <= 0 or seconds[-1] <= 0:
        raise RouteNotFound("Origin and destination are at the same place.")
    return Track(points, miles * (total_miles / miles[-1]), seconds * (total_seconds / seconds[-1]))


ROAD_NUMBER = re.compile(r"^(I|US|[A-Z]{2})[ -]?(\d+)")


def _describe(road_miles: Counter) -> str:
    """Name a route after its longest numbered roads, such as "I-80 / I-35"."""
    numbered = Counter()
    for name, miles in road_miles.items():
        if match := ROAD_NUMBER.match(name):
            numbered[f"{match[1]}-{match[2]}"] += miles
    return " / ".join(name for name, _ in numbered.most_common(2)) or "Local roads"
