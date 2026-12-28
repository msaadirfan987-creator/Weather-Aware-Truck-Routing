# Loom walkthrough script (about 7 minutes)

Before recording: open the hosted app once, because a free server needs up to a minute to wake up.
Look for a trip with bad weather that day (check a national wind or radar map), so that the routes differ.

**0:00 The problem (30 s).** "The fastest route is not always the safest for a loaded truck. This app
compares three routes by the weather at the time the truck gets there."

**0:30 Plan a trip (1 min).** Type the origin and pick a suggestion. Point out that the departure is
in the origin's time zone. Set the load to 35,000 lb, show the hint, and press **Compare routes**.

**1:30 The recommendation (1.5 min).** Read the sign aloud, then its reasons. Compare the three risk
bars. Open the checkpoints and click one: show the ETA, local time zone, wind, rain and snow.

**3:00 The heatmap (1 min).** Press play. "The truck and the weather move together. The line shows
the risk at arrival. The heatmap shows the weather at the slider time." Switch to Wind, Rain, Snow.

**4:00 Load rules (45 s).** Plan the same trip with 20,000 lb and then 42,000 lb. If there is wind of
35 mph or more, the levels change. If not, show the tests in `test_risk.py`.

**4:45 The code (2 min).**
- `risk.py`: thresholds, load rules and `sort_key`, which is the recommendation order.
- `weather.py`: `HourlyForecast.at`, the forecast at the arrival time.
- `routing.py`: how a third route is found when the API returns fewer.
- `heat.ts`: weights computed once, so a slider step takes a few milliseconds.

**6:45 Decisions and limits (30 s).** Whole-mile comparison, No Travel ranks last, validation and
rate limits. Limits: free public APIs, and no rest stops in the travel times.
