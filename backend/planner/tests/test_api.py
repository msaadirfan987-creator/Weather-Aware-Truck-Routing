"""End-to-end API tests. Only the outgoing HTTP call is replaced."""

import json
from datetime import timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase
from django.utils import timezone

from planner.errors import UpstreamError

from .fakes import curved_line, open_meteo_place, valhalla_trip

ORIGIN, DESTINATION = (41.26, -95.93), (39.74, -104.99)  # Omaha to Denver
BULGES = {"north": 1.5, "direct": 0.0, "south": -1.5}


def fake_upstream(weather_at):
    """``weather_at(lat, lon)`` returns keyword arguments for open_meteo_place."""

    def request_json(method, url, *, service, **kwargs):
        if service == "routing":
            trips = [
                valhalla_trip(curved_line(ORIGIN, DESTINATION, BULGES["direct"]), 540, 9.0, "I 80 West"),
                valhalla_trip(curved_line(ORIGIN, DESTINATION, BULGES["north"]), 560, 9.5, "I 90 West"),
                valhalla_trip(curved_line(ORIGIN, DESTINATION, BULGES["south"]), 570, 10.0, "I 70 West"),
            ]
            return 200, {"trip": trips[0], "alternates": [{"trip": trip} for trip in trips[1:]]}
        params = kwargs["params"]
        cells = zip(map(float, params["latitude"].split(",")), map(float, params["longitude"].split(",")))
        places = [
            open_meteo_place(params["start_date"], params["end_date"], **weather_at(lat, lon)) for lat, lon in cells
        ]
        return 200, places if len(places) > 1 else places[0]

    return patch("planner.http.request_json", side_effect=request_json)


def line_lat(lon: float) -> float:
    """Latitude of the direct route at a longitude."""
    share = (lon - ORIGIN[1]) / (DESTINATION[1] - ORIGIN[1])
    return ORIGIN[0] + (DESTINATION[0] - ORIGIN[0]) * share


class PlanApiTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        tomorrow = timezone.now().astimezone(ZoneInfo("America/Chicago")) + timedelta(days=1)
        self.body = {
            "origin": {"lat": ORIGIN[0], "lon": ORIGIN[1]},
            "destination": {"lat": DESTINATION[0], "lon": DESTINATION[1]},
            "departure": f"{tomorrow:%Y-%m-%d}T08:30",
            "load_lb": 35_000,
            "interval_miles": 25,
        }

    def plan(self, **changes):
        return self.client.post("/api/plan", self.body | changes, content_type="application/json")

    def test_calm_weather_prefers_the_fastest_route(self):
        with fake_upstream(lambda lat, lon: {}):
            data = self.plan().json()
        self.assertEqual([route["via"] for route in data["routes"]], ["I-80", "I-90", "I-70"])
        self.assertEqual(data["recommendation"]["status"], "go")
        self.assertIn("30 min faster", data["recommendation"]["reasons"][0])

    def test_storm_on_the_fast_route_changes_the_recommendation(self):
        def storm(lat, lon):
            return {"wind": 47.0} if -101 < lon < -99 and abs(lat - line_lat(lon)) < 0.4 else {}

        with fake_upstream(storm):
            light = self.plan(load_lb=20_000).json()
            heavy = self.plan(load_lb=35_000).json()
        self.assertEqual(light["routes"][0]["via"], "I-90")
        direct = next(route for route in light["routes"] if route["via"] == "I-80")
        self.assertEqual(direct["worst_risk"], 3)
        self.assertAlmostEqual(direct["risk_miles"][3], 112, delta=30)
        direct = next(route for route in heavy["routes"] if route["via"] == "I-80")
        self.assertEqual(direct["worst_risk"], 4)  # 45–54 mph with more than 30,000 lb

    def test_no_safe_route(self):
        with fake_upstream(lambda lat, lon: {"wind": 60.0}):
            data = self.plan().json()
        self.assertEqual(data["recommendation"]["status"], "no_go")

    def test_checkpoints_use_arrival_time_in_local_zones(self):
        with fake_upstream(lambda lat, lon: {}):
            route = self.plan().json()["routes"][0]
        checkpoints = route["checkpoints"]
        self.assertEqual([c["mile"] for c in checkpoints[:3]], [0, 25, 50])
        self.assertEqual(checkpoints[-1]["mile"], 540)
        self.assertIn("T08:30:00", checkpoints[0]["eta"])
        # 9 hours of driving, minus one hour for the change to Mountain Time
        self.assertIn("T16:30:00", checkpoints[-1]["eta"])
        self.assertAlmostEqual(sum(route["risk_miles"]), 540, places=0)
        self.assertEqual(checkpoints[0]["start_mile"], 0)
        self.assertEqual(checkpoints[-1]["end_mile"], 540)

    def test_weather_is_read_at_the_arrival_hour(self):
        """Wind starts everywhere five hours after departure: only later checkpoints see it."""
        departure = timezone.datetime.fromisoformat(self.body["departure"]).replace(tzinfo=ZoneInfo("America/Chicago"))
        utc = departure.astimezone(ZoneInfo("UTC"))
        windy_from = utc.hour + 5

        with fake_upstream(lambda lat, lon: {"wind": lambda hour: 40.0 if hour > windy_from else 5.0}):
            checkpoints = self.plan().json()["routes"][0]["checkpoints"]
        self.assertEqual(checkpoints[4]["risk"], 0)
        self.assertEqual(checkpoints[-1]["risk"], 2)

    def test_invalid_input(self):
        cases = [
            {"load_lb": -1},
            {"load_lb": "nan"},
            {"load_lb": 1e9},
            {"interval_miles": 7},
            {"departure": "2020-01-01T00:00"},
            {"departure": "2026-13-45T99:99"},
            {"departure": f"{timezone.now() + timedelta(days=12):%Y-%m-%dT%H:%M}"},
            {"origin": {"lat": 91, "lon": 0}},
            {"destination": self.body["origin"]},
            {"origin": "Omaha"},
        ]
        with fake_upstream(lambda lat, lon: {}) as upstream:
            for changes in cases:
                with self.subTest(changes=changes):
                    response = self.plan(**changes)
                    self.assertEqual(response.status_code, 400)
                    self.assertIsInstance(response.json()["error"], str)
                    cache.clear()  # keep the rate limit out of this test
        upstream.assert_not_called()

    def test_upstream_failure_is_a_clean_502(self):
        with patch("planner.http.request_json", side_effect=UpstreamError()):
            response = self.plan()
        self.assertEqual(response.status_code, 502)
        self.assertIn("error", response.json())

    def test_rate_limit(self):
        codes = [self.plan(load_lb=-1).status_code for _ in range(14)]
        self.assertEqual(codes.count(429), 2)


class HeatmapApiTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def post(self, **changes):
        path = [[lon, lat] for lat, lon in curved_line(ORIGIN, DESTINATION, 0, 60).tolist()]
        body = {"paths": [path], "start": (timezone.now() + timedelta(minutes=20)).isoformat(), "load_lb": 45_000}
        return self.client.post("/api/heatmap", body | changes, content_type="application/json")

    def test_grid_covers_48_hours(self):
        with fake_upstream(lambda lat, lon: {"wind": 12.0}):
            data = self.post().json()
        self.assertEqual(data["hours"], 50)
        self.assertLessEqual(len(data["nodes"]), 140)
        self.assertGreater(len(data["nodes"]), 30)
        self.assertEqual(len(data["wind"]), len(data["nodes"]))
        self.assertTrue(all(row == [12.0] * 50 for row in data["wind"]))
        self.assertEqual(data["breaks"]["wind"], [25, 35, 35, 45])

    def test_invalid_paths(self):
        for paths in ([], [[[0, 0]]], [[["a", 1], [2, 3]]], [[[-95, 41]] * 301], [[[-95, 41], [500, 41]]]):
            with self.subTest(paths=str(paths)[:40]):
                self.assertEqual(self.post(paths=paths).status_code, 400)


class SecurityHeaderTests(SimpleTestCase):
    def test_headers(self):
        response = self.client.get("/api/health")
        self.assertIn("default-src 'self'", response["Content-Security-Policy"])
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")


class GeocodeApiTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_a_city_comes_before_the_county_of_the_same_name(self):
        def feature(kind, lon, lat):
            properties = {"name": "Pecos", "state": "Texas", "countrycode": "US", "type": kind}
            return {"properties": properties, "geometry": {"coordinates": [lon, lat]}}

        reply = {"features": [feature("county", -102.8065, 30.7857), feature("city", -103.4932, 31.4229)]}
        with patch("planner.geocoding.http.request_json", return_value=(200, reply)):
            places = self.client.get("/api/geocode", {"q": "pecos, tx"}).json()["places"]
        self.assertEqual([place["label"] for place in places], ["Pecos, Texas", "Pecos (county), Texas"])
        self.assertEqual(places[0]["lat"], 31.4229)

    def test_places(self):
        def feature(name, country, lon, lat):
            return {
                "properties": {"name": name, "state": "Nebraska", "countrycode": country},
                "geometry": {"coordinates": [lon, lat]},
            }

        reply = {"features": [feature("Omaha", "US", -95.94, 41.26), feature("Omaha", "FR", 2.0, 48.0)]}
        with patch("planner.http.request_json", return_value=(200, reply)):
            places = self.client.get("/api/geocode", {"q": "omaha"}).json()["places"]
        self.assertEqual(
            places, [{"label": "Omaha, Nebraska", "lat": 41.26, "lon": -95.94, "timezone": "America/Chicago"}]
        )

    def test_city_list_replaces_a_failed_search(self):
        with patch("planner.http.request_json", side_effect=UpstreamError()) as upstream:
            for query in ("denver", "Denver, CO", "denver, colorado"):
                data = self.client.get("/api/geocode", {"q": query}).json()
                self.assertTrue(data["cities_only"])
                self.assertEqual(data["places"][0]["label"], "Denver, Colorado")
            quebec = self.client.get("/api/geocode", {"q": "québec"}).json()["places"][0]
        self.assertEqual(quebec["label"], "Québec, Canada")
        self.assertEqual(upstream.call_count, 1)  # the outage is remembered

    def test_short_query(self):
        self.assertEqual(self.client.get("/api/geocode", {"q": "om"}).status_code, 400)


class VercelConfigTests(SimpleTestCase):
    def test_web_app_has_the_same_security_policy_as_the_api(self):
        config = json.loads((settings.BASE_DIR.parent / "vercel.json").read_text())
        headers = {item["key"]: item["value"] for item in config["services"]["web"]["headers"][0]["headers"]}
        response = self.client.get("/api/health")
        for name, value in headers.items():
            self.assertEqual(response[name], value, name)
