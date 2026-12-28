from django.test import SimpleTestCase

from planner.risk import Risk, RiskProfile, assess, build_profile, coverage, rain_risk, snow_risk, wind_risk

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = Risk


class ThresholdTests(SimpleTestCase):
    def check(self, classify, cases):
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(classify(value), expected)

    def test_wind(self):
        self.check(
            lambda mph: wind_risk(mph, 20_000),
            [(0, LOW), (24.9, LOW), (25, MODERATE), (34.9, MODERATE), (35, HIGH), (44.9, HIGH),
             (45, SEVERE), (54.9, SEVERE), (55, NO_TRAVEL), (90, NO_TRAVEL)],
        )  # fmt: skip

    def test_rain(self):
        self.check(
            rain_risk,
            [(0, LOW), (0.09, LOW), (0.10, MODERATE), (0.25, HIGH), (0.50, SEVERE), (1.00, SEVERE), (1.01, NO_TRAVEL)],
        )

    def test_snow(self):
        self.check(
            snow_risk,
            [(0.4, LOW), (0.5, MODERATE), (1.0, HIGH), (2.0, SEVERE), (3.0, SEVERE), (3.1, NO_TRAVEL)],
        )


class LoadRuleTests(SimpleTestCase):
    def test_wind_by_load(self):
        cases = [
            # wind, load, expected
            (55, 0, NO_TRAVEL),
            (45, 30_000, SEVERE),  # the rule starts ABOVE 30,000 lb
            (45, 30_001, NO_TRAVEL),
            (54, 45_000, NO_TRAVEL),
            (35, 40_000, HIGH),  # the rule starts ABOVE 40,000 lb
            (35, 40_001, SEVERE),
            (44.9, 48_000, SEVERE),
            (34.9, 48_000, MODERATE),
            (24, 48_000, LOW),
        ]
        for wind, load, expected in cases:
            with self.subTest(wind=wind, load=load):
                self.assertEqual(wind_risk(wind, load), expected)

    def test_assessment_reports_the_load_rule_only_when_it_decided(self):
        self.assertTrue(assess(36, 0, 0, 45_000).load_rule)
        self.assertFalse(assess(36, 0, 0, 35_000).load_rule)
        self.assertFalse(assess(60, 0, 0, 45_000).load_rule)
        self.assertFalse(assess(36, 2, 0, 45_000).load_rule)  # rain decided

    def test_worst_condition_wins(self):
        result = assess(wind_mph=30, rain_in_hr=0.6, snow_in_hr=0, load_lb=20_000)
        self.assertEqual((result.risk, result.cause), (SEVERE, "rain"))


def profile(no_travel=0.0, severe=0.0, high=0.0, moderate=0.0, low=500.0, hours=8.0, unknown=0.0):
    miles = {LOW: low, MODERATE: moderate, HIGH: high, SEVERE: severe, NO_TRAVEL: no_travel}
    return RiskProfile(miles, unknown, hours * 3600)


class RankingTests(SimpleTestCase):
    def assertBeats(self, better, worse):
        self.assertLess(better.sort_key, worse.sort_key)

    def test_order_of_the_rules(self):
        self.assertBeats(profile(severe=300, hours=20), profile(no_travel=5))
        self.assertBeats(profile(high=300, hours=20), profile(severe=10))
        self.assertBeats(profile(moderate=400, hours=20), profile(high=10))
        self.assertBeats(profile(hours=9), profile(moderate=200, hours=8))
        self.assertBeats(profile(hours=8), profile(hours=9))

    def test_tiny_risk_differences_do_not_outweigh_time(self):
        self.assertBeats(profile(high=50.4, hours=8), profile(high=50.1, hours=10))

    def test_short_no_travel_stretch_is_never_rounded_away(self):
        self.assertBeats(profile(severe=100), profile(no_travel=0.2))

    def test_unknown_miles_are_not_treated_as_safe(self):
        self.assertBeats(profile(hours=9), profile(unknown=50, hours=8))


class CoverageTests(SimpleTestCase):
    def test_ranges_tile_the_route(self):
        self.assertEqual(coverage([0, 10, 20, 24], 24), [(0, 5), (5, 15), (15, 22), (22, 24)])

    def test_profile_miles_and_average(self):
        result = build_profile([0, 10, 20], [LOW, HIGH, None], 20, 3600)
        self.assertEqual(result.miles[LOW], 5)
        self.assertEqual(result.miles[HIGH], 10)
        self.assertEqual(result.unknown_miles, 5)
        self.assertAlmostEqual(result.average, 20 / 15)
        self.assertEqual(result.worst, HIGH)
