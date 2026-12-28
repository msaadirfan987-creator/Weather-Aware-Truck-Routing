"""Input validation. Nothing reaches the planner or an upstream API unchecked."""

import math
from datetime import datetime, timedelta

from django.utils import timezone
from rest_framework import serializers

from .geocoding import zone_at
from .geometry import haversine

INTERVALS = (10, 25, 50)
MAX_LOAD_LB = 100_000
MAX_STRAIGHT_MILES = 3_200
MAX_DAYS_AHEAD = 10  # leaves room for a multi-day trip inside the 16-day forecast
PAST_TOLERANCE = timedelta(hours=1)

# North America, the area of the place search.
LAT_RANGE = {"min_value": 14.0, "max_value": 72.0}
LON_RANGE = {"min_value": -170.0, "max_value": -50.0}


class GeocodeSerializer(serializers.Serializer):
    q = serializers.CharField(min_length=3, max_length=120)


class FiniteFloatField(serializers.FloatField):
    """Range checks don't catch "nan", because every comparison with it is false."""

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not math.isfinite(value):
            self.fail("invalid")
        return value


class PlaceSerializer(serializers.Serializer):
    lat = FiniteFloatField(**LAT_RANGE)
    lon = FiniteFloatField(**LON_RANGE)


class PlanSerializer(serializers.Serializer):
    origin = PlaceSerializer()
    destination = PlaceSerializer()
    # Wall-clock time at the origin, e.g. "2026-01-31T08:30". No UTC offset.
    departure = serializers.RegexField(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
    load_lb = FiniteFloatField(min_value=0, max_value=MAX_LOAD_LB)
    interval_miles = serializers.ChoiceField(choices=INTERVALS)

    def validate(self, data):
        origin = data["origin"]["lat"], data["origin"]["lon"]
        destination = data["destination"]["lat"], data["destination"]["lon"]
        distance = haversine(*origin, *destination)
        if distance < 1:
            raise serializers.ValidationError("Origin and destination must be at least 1 mile apart.")
        if distance > MAX_STRAIGHT_MILES:
            raise serializers.ValidationError("This trip is too long to plan at once.")
        try:
            local = datetime.fromisoformat(data["departure"])
        except ValueError:
            raise serializers.ValidationError("Enter a valid departure date and time.") from None
        departure = local.replace(tzinfo=zone_at(*origin))
        now = timezone.now()
        if departure < now - PAST_TOLERANCE:
            raise serializers.ValidationError("The departure time has already passed at the origin.")
        if departure > now + timedelta(days=MAX_DAYS_AHEAD):
            raise serializers.ValidationError(f"Choose a departure within the next {MAX_DAYS_AHEAD} days.")
        return {
            "origin": origin,
            "destination": destination,
            "departure": departure,
            "load_lb": data["load_lb"],
            "interval": data["interval_miles"],
        }


class PathField(serializers.Field):
    """A line of [lon, lat] pairs. A plain field, because nested DRF lists are slow."""

    MAX_POINTS = 300

    def to_internal_value(self, value):
        if not isinstance(value, list) or not 2 <= len(value) <= self.MAX_POINTS:
            raise serializers.ValidationError(f"A path needs 2 to {self.MAX_POINTS} points.")
        if not all(self._is_position(point) for point in value):
            raise serializers.ValidationError("A path has an invalid position.")
        return value

    @staticmethod
    def _is_position(point) -> bool:
        return (
            isinstance(point, list)
            and len(point) == 2
            and all(type(number) in (int, float) and math.isfinite(number) for number in point)
            and LON_RANGE["min_value"] <= point[0] <= LON_RANGE["max_value"]
            and LAT_RANGE["min_value"] <= point[1] <= LAT_RANGE["max_value"]
        )


class HeatmapSerializer(serializers.Serializer):
    paths = serializers.ListField(child=PathField(), min_length=1, max_length=3)
    start = serializers.DateTimeField()
    load_lb = FiniteFloatField(min_value=0, max_value=MAX_LOAD_LB)

    def validate_start(self, value):
        now = timezone.now()
        if not now - 2 * PAST_TOLERANCE <= value <= now + timedelta(days=MAX_DAYS_AHEAD, hours=1):
            raise serializers.ValidationError("The start time is outside the forecast range.")
        return value
