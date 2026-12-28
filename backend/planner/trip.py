"""Plan a trip: routes, checkpoints with weather at arrival time, risk and ranking."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from . import weather
from .geocoding import zone_at
from .geometry import MILES_PER_DEGREE
from .risk import (
    Assessment,
    Risk,
    RiskProfile,
    assess,
    build_profile,
    coverage,
)
from .routing import EMPTY_TRUCK_LB, RouteOption, find_routes

# Forecast grid, finest first. The finest one within the budget is used, so that one
# plan plus its heatmap stays below the weather API's 600 places per minute.
GRID_SIZES = (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5)  # degrees
MAX_WEATHER_CELLS = 420
DISPLAY_TOLERANCE_MILES = 0.03
LEGAL_GROSS_LB = 80_000


@dataclass(frozen=True)
class Checkpoint:
    mile: float
    start_mile: float  # the stretch of road this checkpoint speaks for
    end_mile: float
    lat: float
    lon: float
    eta: datetime  # local time at the checkpoint
    conditions: weather.Conditions | None
    assessment: Assessment | None

    @property
    def risk(self) -> Risk | None:
        return self.assessment.risk if self.assessment else None


@dataclass(frozen=True)
class AnalyzedRoute:
    option: RouteOption
    checkpoints: list[Checkpoint]
    profile: RiskProfile


def checkpoint_miles(total_miles: float, interval: int) -> list[float]:
    """0, interval, 2 × interval, … and always the destination.

    A last regular mark that almost touches the destination is dropped.
    """
    marks = [float(mile) for mile in range(0, int(total_miles) + 1, interval)]
    if len(marks) > 1 and total_miles - marks[-1] < interval * 0.1:
        marks.pop()
    return [*marks, total_miles]


def plan_trip(
    origin: tuple[float, float],
    destination: tuple[float, float],
    departure: datetime,
    load_lb: float,
    interval: int,
) -> dict:
    """``departure`` is timezone-aware, in the origin's zone."""
    route_set = find_routes(origin, destination, load_lb)
    marks = [checkpoint_miles(route.track.total_miles, interval) for route in route_set.routes]
    samples = [route.track.at_miles(miles) for route, miles in zip(route_set.routes, marks)]

    grid = _choose_grid(np.concatenate([positions for positions, _ in samples]))
    latest = departure + timedelta(seconds=max(route.track.total_seconds for route in route_set.routes))
    cells = {weather.snap(lat, lon, grid) for positions, _ in samples for lat, lon in positions.tolist()}
    forecasts = weather.fetch(cells, _utc(departure), _utc(latest))

    analyzed = []
    for route, miles, (positions, seconds) in zip(route_set.routes, marks, samples):
        checkpoints = []
        stretches = coverage(miles, route.track.total_miles)
        for mile, (start, end), (lat, lon), second in zip(miles, stretches, positions.tolist(), seconds.tolist()):
            eta = _utc(departure) + timedelta(seconds=second)
            conditions = forecasts[weather.snap(lat, lon, grid)].at(eta)
            assessment = conditions and assess(
                conditions.wind_mph, conditions.rain_in_hr, conditions.snow_in_hr, load_lb
            )
            local_eta = eta.astimezone(zone_at(lat, lon))
            checkpoints.append(Checkpoint(mile, start, end, lat, lon, local_eta, conditions, assessment))
        profile = build_profile(
            miles, [checkpoint.risk for checkpoint in checkpoints], route.track.total_miles, route.track.total_seconds
        )
        analyzed.append(AnalyzedRoute(route, checkpoints, profile))
    analyzed.sort(key=lambda route: route.profile.sort_key)

    return {
        "departure": departure.isoformat(),
        "load_lb": load_lb,
        "interval_miles": interval,
        "routes": [_serialize(route, "ABC"[rank]) for rank, route in enumerate(analyzed)],
        "recommendation": recommend(analyzed),
        "notices": _notices(route_set, load_lb, analyzed, grid, interval),
        "sources": {"routing": route_set.provider, "weather": "Open-Meteo", "weather_grid_degrees": grid},
    }


def _utc(moment: datetime) -> datetime:
    return moment.astimezone(weather.UTC)


def _choose_grid(positions: np.ndarray) -> float:
    for size in GRID_SIZES:
        if len({weather.snap(lat, lon, size) for lat, lon in positions.tolist()}) <= MAX_WEATHER_CELLS:
            return size
    return GRID_SIZES[-1]


# --- Wording -------------------------------------------------------------------


def recommend(ranked: Sequence[AnalyzedRoute]) -> dict:
    """Explain the ranking. ``ranked`` is sorted, best first."""
    best = ranked[0].profile
    if best.miles[Risk.NO_TRAVEL] > 0:
        status = "no_go"
        headline = "Do not depart at this time"
        reasons = ["Every route has No Travel conditions. Route A has the fewest No Travel miles."]
    else:
        caution = best.worst is None or best.worst >= Risk.HIGH or best.unknown_miles > 0
        status = "caution" if caution else "go"
        headline = "Take Route A, with caution" if caution else "Take Route A"
        reasons = []
    reasons += [_compare(best, other.profile, "ABC"[rank]) for rank, other in enumerate(ranked[1:], start=1)]
    return {"route": "A", "status": status, "headline": headline, "reasons": reasons}


def _compare(best: RiskProfile, other: RiskProfile, name: str) -> str:
    """Say which rule decided between the best route and another one."""
    minutes = round((other.travel_seconds - best.travel_seconds) / 60)
    if minutes > 0:
        time_note = f"and saves {format_minutes(minutes)}"
    elif minutes < 0:
        time_note = f"for {format_minutes(-minutes)} more driving"
    else:
        time_note = "in the same time"
    names = ("No Travel", "Severe", "High")
    for label, ours, theirs in zip(names, best.sort_key, other.sort_key):
        if ours != theirs:
            if ours == 0:
                return f"Avoids the {theirs:,} {label} miles of Route {name}, {time_note}."
            return f"{ours:,} {label} miles against {theirs:,} on Route {name}, {time_note}."
    if best.sort_key[3] != other.sort_key[3]:
        return (
            f"Lower average risk than Route {name} "
            f"({best.sort_key[3]:.1f} against {other.sort_key[3]:.1f} out of 4), {time_note}."
        )
    if minutes > 0:
        return f"Same weather risk as Route {name}, but {format_minutes(minutes)} faster."
    return f"Same weather risk and travel time as Route {name}."


def format_minutes(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return " ".join(filter(None, [f"{hours} h" if hours else "", f"{rest} min" if rest or not hours else ""]))


def summarize(route: AnalyzedRoute) -> str:
    """One sentence about the worst weather on the route."""
    known = [checkpoint for checkpoint in route.checkpoints if checkpoint.assessment]
    if not known:
        return "No forecast is available for this route."
    worst = max(known, key=lambda c: (c.risk, c.conditions.wind_mph))
    if worst.risk is Risk.LOW:
        return "Low risk the whole way."
    c = worst.conditions
    cause = {
        "wind": f"{c.wind_mph:.0f} mph wind",
        "rain": f"{c.rain_in_hr:.2f} in/hr rain",
        "snow": f"{c.snow_in_hr:.1f} in/hr snow",
    }[worst.assessment.cause]
    when = f"{worst.eta:%a} {worst.eta:%I:%M %p}".replace(" 0", " ")
    miles = route.profile.miles[worst.risk]
    load_note = " (raised by your load)" if worst.assessment.load_rule else ""
    return (
        f"{worst.risk.label} for {miles:,.0f} mi{load_note}. "
        f"Worst point: {cause} near mile {worst.mile:,.0f}, {when} {worst.eta:%Z}."
    )


def _notices(route_set, load_lb: float, routes: Sequence[AnalyzedRoute], grid: float, interval: int) -> list[str]:
    notices = []
    if len(route_set.routes) < 3:
        notices.append(f"The router found only {len(route_set.routes)} different route option(s) for this trip.")
    if not route_set.truck_profile:
        notices.append(
            "The truck router could not plan this trip (its limit is about 930 miles). These routes come from a "
            "car router with truck-adjusted times, so check them for truck restrictions."
        )
    if load_lb + EMPTY_TRUCK_LB > LEGAL_GROSS_LB:
        notices.append(
            f"With a typical {EMPTY_TRUCK_LB:,} lb empty truck, this load is above the 80,000 lb federal gross "
            "limit. You may need a permit."
        )
    grid_miles = grid * MILES_PER_DEGREE
    if grid_miles > interval * 1.1:
        notices.append(
            f"This is a long trip, so neighbouring checkpoints share forecasts on a {grid_miles:.0f}-mile grid. "
            "Every checkpoint still uses its own arrival time."
        )
    if any(route.profile.unknown_miles for route in routes):
        notices.append("Part of the trip has no forecast. Those miles count as High risk in the ranking.")
    return notices


# --- JSON ------------------------------------------------------------------------


def _serialize(route: AnalyzedRoute, name: str) -> dict:
    display = route.option.track.simplified(DISPLAY_TOLERANCE_MILES)
    profile = route.profile
    return {
        "id": name,
        "via": route.option.name,
        "distance_miles": round(profile_total(profile), 1),
        "duration_seconds": round(profile.travel_seconds),
        "arrival": route.checkpoints[-1].eta.isoformat(),
        "arrival_zone": f"{route.checkpoints[-1].eta:%Z}",
        "summary": summarize(route),
        "worst_risk": profile.worst,
        "average_risk": round(profile.average, 2),
        # Two decimals: 62.49 sent as 62.5 would show as 63 on the card but 62 in the reasons.
        "risk_miles": [round(profile.miles[level], 2) for level in Risk],
        "unknown_miles": round(profile.unknown_miles, 2),
        # Column arrays keep the payload small for long routes.
        "path": {
            "coordinates": [[round(lon, 5), round(lat, 5)] for lat, lon in display.points.tolist()],
            "miles": [round(mile, 2) for mile in display.miles.tolist()],
            "seconds": [round(second) for second in display.seconds.tolist()],
        },
        "checkpoints": [_serialize_checkpoint(checkpoint) for checkpoint in route.checkpoints],
    }


def profile_total(profile: RiskProfile) -> float:
    return sum(profile.miles.values()) + profile.unknown_miles


def _serialize_checkpoint(checkpoint: Checkpoint) -> dict:
    conditions, assessment = checkpoint.conditions, checkpoint.assessment
    return {
        "mile": round(checkpoint.mile, 1),
        "start_mile": round(checkpoint.start_mile, 2),
        "end_mile": round(checkpoint.end_mile, 2),
        "lat": round(checkpoint.lat, 5),
        "lon": round(checkpoint.lon, 5),
        "eta": checkpoint.eta.isoformat(timespec="seconds"),
        "zone": f"{checkpoint.eta:%Z}",
        "risk": assessment and assessment.risk,
        "cause": assessment and assessment.cause,
        "load_rule": bool(assessment and assessment.load_rule),
        "wind_mph": conditions and round(conditions.wind_mph, 1),
        "gust_mph": conditions and conditions.gust_mph and round(conditions.gust_mph, 1),
        "rain_in_hr": conditions and round(conditions.rain_in_hr, 3),
        "snow_in_hr": conditions and round(conditions.snow_in_hr, 2),
    }
