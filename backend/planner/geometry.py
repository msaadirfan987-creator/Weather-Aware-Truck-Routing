"""Small geometry toolkit for (lat, lon) paths, distances in miles."""

from dataclasses import dataclass

import numpy as np

EARTH_RADIUS_MILES = 3958.8
MILES_PER_DEGREE = 69.0


def haversine(lat1, lon1, lat2, lon2):
    """Great-circle distance in miles. Works on numbers and arrays."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


def cumulative_miles(points: np.ndarray) -> np.ndarray:
    steps = haversine(points[:-1, 0], points[:-1, 1], points[1:, 0], points[1:, 1])
    return np.concatenate([[0.0], np.cumsum(steps)])


def decode_polyline6(encoded: str) -> np.ndarray:
    """Decode a Google-style polyline with six decimals into an (n, 2) lat/lon array."""
    values, shift, chunk = [], 0, 0
    for char in encoded:
        byte = ord(char) - 63
        chunk |= (byte & 0x1F) << shift
        shift += 5
        if byte < 0x20:
            values.append(~(chunk >> 1) if chunk & 1 else chunk >> 1)
            shift = chunk = 0
    deltas = np.array(values, dtype=np.int64).reshape(-1, 2)
    return np.cumsum(deltas, axis=0) / 1e6


def _planar(points: np.ndarray, reference_lat: float) -> np.ndarray:
    """Project to local miles. Accurate enough for corridor-sized comparisons."""
    return np.column_stack(
        [points[:, 1] * MILES_PER_DEGREE * np.cos(np.radians(reference_lat)), points[:, 0] * MILES_PER_DEGREE]
    )


def simplify_indices(points: np.ndarray, tolerance_miles: float) -> np.ndarray:
    """Douglas–Peucker. Returns the indices of the points to keep."""
    xy = _planar(points, float(points[:, 0].mean()))
    keep = np.zeros(len(points), dtype=bool)
    keep[[0, -1]] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        if last - first < 2:
            continue
        distances = _distance_to_segment(xy[first + 1 : last], xy[first], xy[last])
        offset = int(distances.argmax())
        if distances[offset] > tolerance_miles:
            middle = first + 1 + offset
            keep[middle] = True
            stack += [(first, middle), (middle, last)]
    return np.flatnonzero(keep)


def _distance_to_segment(points: np.ndarray, start: np.ndarray, end: np.ndarray) -> np.ndarray:
    direction = end - start
    length_squared = float(direction @ direction)
    t = np.clip((points - start) @ direction / length_squared, 0, 1) if length_squared else np.zeros(len(points))
    return np.hypot(*(points - (start + t[:, None] * direction)).T)


def distance_to_path(points: np.ndarray, path: np.ndarray) -> np.ndarray:
    """Distance in miles from every point to the nearest segment of a path."""
    reference = float(path[:, 0].mean())
    xy, line = _planar(points, reference), _planar(path, reference)
    best = np.full(len(points), np.inf)
    for start, end in zip(line[:-1], line[1:]):
        np.minimum(best, _distance_to_segment(xy, start, end), out=best)
    return best


@dataclass(frozen=True)
class Track:
    """A route line where every vertex knows its mile and its driving time."""

    points: np.ndarray  # (n, 2) lat/lon
    miles: np.ndarray  # cumulative, non-decreasing
    seconds: np.ndarray  # cumulative, non-decreasing

    @property
    def total_miles(self) -> float:
        return float(self.miles[-1])

    @property
    def total_seconds(self) -> float:
        return float(self.seconds[-1])

    def at_miles(self, marks) -> tuple[np.ndarray, np.ndarray]:
        """Interpolate positions and driving seconds at the given mile marks."""
        lat = np.interp(marks, self.miles, self.points[:, 0])
        lon = np.interp(marks, self.miles, self.points[:, 1])
        return np.column_stack([lat, lon]), np.interp(marks, self.miles, self.seconds)

    def simplified(self, tolerance_miles: float) -> "Track":
        index = simplify_indices(self.points, tolerance_miles)
        return Track(self.points[index], self.miles[index], self.seconds[index])
