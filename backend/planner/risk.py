"""Weather risk rules and route ranking.

This module is pure logic: no I/O and no Django. All thresholds live here, and the
browser receives them from the API, so the rules exist in exactly one place.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()


# Lower bounds of Moderate, High, Severe and No Travel.
# Wind reaches a level AT its bound ("≥55 mph" is No Travel).
WIND_BREAKS = (25.0, 35.0, 45.0, 55.0)  # mph
# For rain and snow, only a value ABOVE the last bound is No Travel (">1.00 in/hr").
RAIN_BREAKS = (0.10, 0.25, 0.50, 1.00)  # inches per hour
SNOW_BREAKS = (0.5, 1.0, 2.0, 3.0)  # inches per hour

HEAVY_LOAD_LB = 30_000  # above this, 45–54 mph wind is No Travel
VERY_HEAVY_LOAD_LB = 40_000  # above this, 35–44 mph wind is Severe


def wind_breaks(load_lb: float) -> tuple[float, float, float, float]:
    """Wind bounds after the load rules, which lower a bound for heavier loads."""
    moderate, high, severe, no_travel = WIND_BREAKS
    if load_lb > HEAVY_LOAD_LB:
        no_travel = severe
    if load_lb > VERY_HEAVY_LOAD_LB:
        severe = high
    return moderate, high, severe, no_travel


def wind_risk(mph: float, load_lb: float) -> Risk:
    return Risk(sum(mph >= bound for bound in wind_breaks(load_lb)))


def _precipitation_risk(rate: float, breaks: Sequence[float]) -> Risk:
    if rate > breaks[-1]:
        return Risk.NO_TRAVEL
    return Risk(sum(rate >= bound for bound in breaks[:-1]))


def rain_risk(inches_per_hour: float) -> Risk:
    return _precipitation_risk(inches_per_hour, RAIN_BREAKS)


def snow_risk(inches_per_hour: float) -> Risk:
    return _precipitation_risk(inches_per_hour, SNOW_BREAKS)


@dataclass(frozen=True)
class Assessment:
    risk: Risk
    cause: str | None  # "wind", "rain" or "snow"; None when everything is Low
    load_rule: bool  # True when the load raised the wind risk


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> Assessment:
    """Classify a checkpoint. The worst single condition decides."""
    levels = {
        "wind": wind_risk(wind_mph, load_lb),
        "rain": rain_risk(rain_in_hr),
        "snow": snow_risk(snow_in_hr),
    }
    cause = max(levels, key=levels.__getitem__)
    risk = levels[cause]
    if risk is Risk.LOW:
        return Assessment(risk, None, False)
    return Assessment(risk, cause, cause == "wind" and risk > wind_risk(wind_mph, load_lb=0))


@dataclass(frozen=True)
class RiskProfile:
    """Miles of one route at each risk level."""

    miles: dict[Risk, float]
    unknown_miles: float
    travel_seconds: float

    @property
    def average(self) -> float:
        """Mile-weighted mean on a 0 (Low) to 4 (No Travel) scale."""
        known = sum(self.miles.values())
        return sum(level * miles for level, miles in self.miles.items()) / known if known else 0.0

    @property
    def worst(self) -> Risk | None:
        return max((level for level, miles in self.miles.items() if miles > 0), default=None)

    @property
    def sort_key(self) -> tuple[int, int, int, float, float]:
        """Best route first.

        A route with No Travel miles always loses to one without. Then follow the four
        rules of the brief. Miles are compared as whole miles and the average to one
        decimal: finer differences are below forecast accuracy, and must not outweigh
        travel time. Miles without a forecast count as High, never as safe.
        """
        return (
            math.ceil(self.miles[Risk.NO_TRAVEL]),  # even a short closed stretch counts
            round(self.miles[Risk.SEVERE]),
            round(self.miles[Risk.HIGH] + self.unknown_miles),
            round(self.average, 1),
            self.travel_seconds,
        )


def build_profile(
    checkpoint_miles: Sequence[float],
    risks: Sequence[Risk | None],
    total_miles: float,
    travel_seconds: float,
) -> RiskProfile:
    """Each checkpoint speaks for the road up to halfway to its neighbours."""
    miles = dict.fromkeys(Risk, 0.0)
    unknown = 0.0
    for (start, end), risk in zip(coverage(checkpoint_miles, total_miles), risks, strict=True):
        if risk is None:
            unknown += end - start
        else:
            miles[risk] += end - start
    return RiskProfile(miles, unknown, travel_seconds)


def coverage(checkpoint_miles: Sequence[float], total_miles: float) -> list[tuple[float, float]]:
    """The mile range that each checkpoint represents. The ranges tile the whole route."""
    middles = [(a + b) / 2 for a, b in zip(checkpoint_miles, checkpoint_miles[1:])]
    edges = [0.0, *middles, total_miles]
    return list(zip(edges, edges[1:]))
