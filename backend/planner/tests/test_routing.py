from unittest.mock import patch

import numpy as np
from django.core.cache import cache
from django.test import SimpleTestCase

from planner.errors import RouteNotFound, UpstreamError
from planner.geometry import Track, cumulative_miles, decode_polyline6, distance_to_path, haversine
from planner.routing import backtrack_miles, detour_point, find_routes

from .fakes import curved_line, encode_polyline6, valhalla_trip

ORIGIN, DESTINATION = (41.0, -96.0), (41.0, -90.0)


def trip(bulge, hours=5.0):
    return valhalla_trip(curved_line(ORIGIN, DESTINATION, bulge), 320, hours)


class GeometryTests(SimpleTestCase):
    def test_polyline_round_trip(self):
        points = curved_line(ORIGIN, DESTINATION, 0.5)
        np.testing.assert_allclose(decode_polyline6(encode_polyline6(points)), points, atol=1e-6)

    def test_known_distance(self):
        # Chicago to Denver, about 920 miles in a straight line
        self.assertAlmostEqual(float(haversine(41.8781, -87.6298, 39.7392, -104.9903)), 919, delta=3)

    def test_track_interpolates_and_simplifies(self):
        points = curved_line(ORIGIN, DESTINATION, 0.5)
        miles = cumulative_miles(points)
        track = Track(points, miles, miles * 60)
        _, seconds = track.at_miles([100.0])
        self.assertAlmostEqual(seconds[0], 6000)
        simple = track.simplified(0.5)
        self.assertLess(len(simple.points), 40)
        self.assertLess(distance_to_path(points, simple.points).max(), 0.6)
        self.assertEqual(simple.total_miles, track.total_miles)

    def test_detour_points_are_on_opposite_sides(self):
        points = curved_line(ORIGIN, DESTINATION, 0)
        track = Track(points, cumulative_miles(points), cumulative_miles(points))
        south, north = detour_point(track, 0.15), detour_point(track, -0.15)
        self.assertLess(south[0], 41 - 0.5)
        self.assertGreater(north[0], 41 + 0.5)


class FindRoutesTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def find(self, *replies):
        with patch("planner.routing.http.request_json", side_effect=replies) as request:
            return find_routes(ORIGIN, DESTINATION, 30_000), request

    def test_three_alternatives_in_one_request(self):
        reply = {"trip": trip(0, 5.2), "alternates": [{"trip": trip(0.5, 5.0)}, {"trip": trip(-0.5, 5.6)}]}
        result, request = self.find((200, reply))
        self.assertEqual(request.call_count, 1)
        hours = [round(route.track.total_seconds / 3600, 1) for route in result.routes]
        self.assertEqual(hours, [5.0, 5.2, 5.6])
        self.assertEqual(result.routes[0].name, "I-80")
        body = request.call_args.kwargs["json"]
        self.assertEqual(body["costing"], "truck")
        self.assertAlmostEqual(body["costing_options"]["truck"]["weight"], 28.58)

    def test_missing_alternatives_are_filled_and_duplicates_skipped(self):
        result, request = self.find(
            (200, {"trip": trip(0)}),
            (200, {"trip": trip(0.001)}),  # the same road again
            (200, {"trip": trip(0.6)}),
            (200, {"trip": trip(-0.6)}),
        )
        self.assertEqual(len(result.routes), 3)
        self.assertEqual(request.call_count, 4)

    def test_absurd_detours_are_rejected(self):
        replies = [(200, {"trip": trip(0)}), *[(200, {"trip": trip(1, hours=12)})] * 4]
        result, _ = self.find(*replies)
        self.assertEqual(len(result.routes), 1)

    def test_out_and_back_detours_are_rejected(self):
        # Direct to the middle, 0.6 degrees south on a side road, back up, and on.
        west, east = curved_line(ORIGIN, (41.0, -93.0), 0), curved_line((41.0, -93.0), DESTINATION, 0)
        spur = curved_line((41.0, -93.0), (40.4, -93.0), 0)
        path = np.concatenate([west, spur[1:], spur[::-1][1:], east[1:]])
        there_and_back = (200, {"trip": valhalla_trip(path, 400, 6)})
        result, _ = self.find((200, {"trip": trip(0)}), there_and_back, (200, {"trip": trip(0.6)}), there_and_back,
                              there_and_back)  # fmt: skip
        self.assertEqual(len(result.routes), 2)
        self.assertGreater(backtrack_miles(Track(path, cumulative_miles(path), cumulative_miles(path))), 70)

    def test_no_route(self):
        with self.assertRaises(RouteNotFound):
            self.find((400, {"error_code": 442}))

    def test_falls_back_to_osrm(self):
        points = curved_line(ORIGIN, DESTINATION, 0)

        def route(bulge):
            return {
                "geometry": encode_polyline6(curved_line(ORIGIN, DESTINATION, bulge)),
                "distance": 500_000,
                "duration": 18_000,
                "legs": [{"annotation": {"duration": [45] * (len(points) - 1)},
                          "steps": [{"ref": "US 30", "distance": 500_000}]}],
            }  # fmt: skip

        result, _ = self.find(
            UpstreamError("down"), (200, {"code": "Ok", "routes": [route(0), route(0.6), route(-0.6)]})
        )
        self.assertFalse(result.truck_profile)
        self.assertEqual(len(result.routes), 3)
        self.assertEqual(result.routes[0].name, "US-30")
        self.assertAlmostEqual(result.routes[0].track.total_seconds, 18_000 * 1.12)
