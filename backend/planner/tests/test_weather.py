from datetime import UTC, datetime, timedelta

from django.test import SimpleTestCase

from planner.weather import HourlyForecast, parse_place

START = datetime(2026, 1, 10, tzinfo=UTC)


def place(units="inch"):
    return {
        "hourly_units": {"snowfall": units},
        "hourly": {
            "time": [int((START + timedelta(hours=h)).timestamp()) for h in range(4)],
            "wind_speed_10m": [10, 20, 40, 40],
            "wind_gusts_10m": [15, 25, 50, 55],
            "rain": [0.0, 0.1, 0.2, None],
            "showers": [0.0, 0.05, None, None],
            "snowfall": [0.0, 2.54, 0.0, 0.0],
        },
    }


class ForecastTests(SimpleTestCase):
    def test_wind_is_interpolated_between_hours(self):
        self.assertAlmostEqual(parse_place(place()).at(START + timedelta(minutes=90)).wind_mph, 30)

    def test_precipitation_is_taken_from_the_hour_being_driven(self):
        # The provider stamps the sum of 00:00–01:00 as 01:00.
        forecast = parse_place(place())
        self.assertAlmostEqual(forecast.at(START + timedelta(minutes=30)).rain_in_hr, 0.15)
        self.assertAlmostEqual(forecast.at(START + timedelta(minutes=70)).rain_in_hr, 0.2)

    def test_metric_snow_is_converted(self):
        self.assertAlmostEqual(parse_place(place("cm")).at(START).snow_in_hr, 1.0)
        self.assertAlmostEqual(parse_place(place("inch")).at(START).snow_in_hr, 2.54)

    def test_missing_values_are_unknown_not_calm(self):
        forecast = parse_place(place())
        self.assertIsNone(forecast.at(START + timedelta(hours=2, minutes=5)))
        self.assertIsNone(forecast.at(START - timedelta(minutes=1)))
        self.assertIsNone(forecast.at(START + timedelta(hours=9)))

    def test_window_pads_with_none(self):
        forecast = HourlyForecast(START, [1, 2, 3], [1, 2, 3], [0, 0, 0], [0, 0, 0])
        self.assertEqual(forecast.window(START + timedelta(hours=2), 3).wind, [3, None, None])
