# Clear Haul: weather-aware truck routing

A React + Django app that compares three truck routes and recommends the safest one, based on the
weather the truck will meet at each point, the load weight and the travel time.

**Live app:** https://weather-aware-truck-routing-gray.vercel.app

## Run it

You need Python 3.12+ and Node 22+. No API keys and no database are needed.

```bash
# Terminal 1: API on http://127.0.0.1:8000
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
DJANGO_DEBUG=1 python manage.py runserver
# Windows PowerShell: $env:DJANGO_DEBUG=1; python manage.py runserver

# Terminal 2: web app on http://localhost:5173
cd frontend
npm install
npm run dev
```

Tests: `DJANGO_DEBUG=1 python manage.py test` in `backend`, and `npm test` in `frontend`.

## How it works

```
React (form, map, slider) ──► Django API ──► Valhalla    truck routes (fallback: OSRM)
        ▲                        │     ├──► Open-Meteo  hourly forecast
        └── OpenFreeMap tiles    │     └──► Photon      place search
                                 └── risk rules, ranking, cache, rate limits
```

| Endpoint | Purpose |
| --- | --- |
| `GET /api/geocode?q=` | Place suggestions with their time zones |
| `POST /api/plan` | Three routes with checkpoints, risk, ranking and recommendation |
| `POST /api/heatmap` | Hourly weather on a grid around the routes, 0–48 h after departure |

| File | Contents |
| --- | --- |
| `backend/planner/risk.py` | Thresholds, load rules and ranking. Pure functions, no I/O. |
| `backend/planner/routing.py` | Valhalla and OSRM clients, and the search for a third route |
| `backend/planner/weather.py` | Forecast client, batching and cache |
| `backend/planner/trip.py` | Combines the parts into a plan |
| `backend/planner/geocoding.py`, `cities.py` | Place search, with an offline city list as a fallback |
| `backend/planner/heatmap.py` | Weather grid around the routes |
| `frontend/src/lib/heat.ts` | Heatmap drawing |
| `frontend/src/components/` | Form, results, map and timeline |

### Three routes

Valhalla's truck profile gets the gross weight: the load plus a typical 33,000 lb empty truck. It returns up to three routes, but often fewer on long trips. In that case the app also asks for
routes through a main road left or right of the trip's middle. It drops a route that shares more than
85% of its road with another one, or that takes more than 1.75 times as long as the fastest.

The public Valhalla server plans up to 1,500 km (about 930 miles). Longer trips use OSRM's car routes
with 12% more time, and the app says so.

### Weather at the arrival time

- There is a checkpoint every 10, 25 or 50 miles, plus one at the destination.
- The ETA of a checkpoint uses the router's own time for each part of the road, not one average speed.
- Wind is interpolated between the two hours around the ETA. Rain and snow come from the hour in which
  the truck passes. (Open-Meteo stamps a sum at the *end* of its hour; the app corrects for that.)
- A missing forecast is "No forecast", never "Low".

### Risk

The worst of wind, rain and snow decides the level of a checkpoint.

| | Low | Moderate | High | Severe | No Travel |
| --- | --- | --- | --- | --- | --- |
| Wind (mph) | < 25 | 25–34 | 35–44 | 45–54 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | > 3.0 |

- Load above 30,000 lb: 45–54 mph is No Travel. Load above 40,000 lb: 35–44 mph is Severe.
- A value on a shared bound (such as 0.25) gets the higher level, except the last bound: exactly 1.00
  is still Severe, because No Travel is "> 1.00".
- Wind means sustained wind. Gusts are shown in the checkpoint popup and do not change the level.

### Recommendation

Each checkpoint stands for the road up to halfway to its neighbours, which gives miles per level.
Routes are then sorted by:

1. fewest No Travel miles (such a route is not drivable, so it goes last)
2. fewest Severe miles
3. fewest High miles
4. lowest average risk (weighted by miles, 0 = Low to 4 = No Travel)
5. shortest travel time

Miles are compared as whole miles and the average to one decimal. Without this, a difference of 0.1
mile, which no forecast can support, would outweigh hours of driving. If every route has No Travel
miles, the app says not to depart.

### Heatmap

MapLibre's built-in heatmap shows point *density*, so it would show where the checkpoints are, not
how bad the weather is. This app draws its own:

- The server sends 50 hours of raw wind, rain and snow for a grid around the routes, in one response.
  Moving the slider needs no network request.
- The browser computes once which grid points affect which pixel. Each slider step is then a weighted
  sum per pixel, which is fast enough to animate, and is uploaded to the GPU as one small texture.
- Values are interpolated first and classified after that, with the thresholds that the server sent.
  Colors therefore always match the risk rules and the load.

In a browser without WebGL2 (for example with hardware acceleration off), the app draws the routes,
heatmap and truck on a plain canvas instead, without the background map.

The route line shows the risk **at the truck's arrival time**. The heatmap shows the weather **at the
slider time**. They agree where the truck icon is.

## Security

- **Input:** every field is validated (type, range, length, finite numbers) before any other work.
- **Rate limits** per client and endpoint, which also protect the free upstream APIs. On Vercel each
  function instance counts on its own, unless `REDIS_URL` gives them a shared cache.
- **Upstream calls** go to fixed hosts, with timeouts and without redirects. Users can't choose a URL.
- **Errors** shown to users never contain internal details.
- **Headers:** strict Content-Security-Policy, HSTS, no framing, no MIME sniffing.
- **Secrets:** there are none to leak. No upstream service needs a key, and the app signs nothing, so
  Django's secret key is random for each process. `DEBUG` is off unless switched on.
- **Privacy:** no accounts, cookies or database. The container runs as a non-root user.

`TRUSTED_PROXIES` is set automatically on Vercel. Elsewhere it must equal the number of reverse proxies in front of the app. If it is too low, all
users share one rate limit. If it is too high, a client can evade the limit. The value 3 for Render
comes from [a user report](https://community.render.com/t/what-number-of-proxies-sit-in-front-of-an-express-app-deployed-on-render/35981),
not from Render's documentation.

## Deploy

**Vercel** (web app and API in one project): open
[the import page](https://vercel.com/new/import?s=https://github.com/msaadirfan987-creator/Weather-Aware-Truck-Routing),
keep the Root Directory at the repository root, and press **Deploy**. `vercel.json` defines both
services and no environment variables are needed. Every push to `main` then deploys by itself.

**Docker, or Render:** the `Dockerfile` builds everything into one container, and `render.yaml` is a
ready blueprint (**New → Blueprint** in Render).

| Variable | Meaning |
| --- | --- |
| `DJANGO_SECRET_KEY` | Optional. Needed once a feature signs data. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names. Vercel's and Render's own are added automatically. |
| `BEHIND_HTTPS_PROXY` | `1` behind a proxy that ends TLS: turns on the HTTPS redirect and HSTS |
| `TRUSTED_PROXIES` | See Security |
| `REDIS_URL` | Optional shared cache, needed when you run more than one process |
| `VALHALLA_URL`, `OSRM_URL`, `OPEN_METEO_URL`, `PHOTON_URL` | Optional own or paid servers |
| `OPEN_METEO_API_KEY` | For a paid plan, with `OPEN_METEO_URL=https://customer-api.open-meteo.com` |

## Limits

- The upstream services are free public servers with fair-use rules. Open-Meteo's free tier is for
  non-commercial use. A real fleet product needs paid or self-hosted ones.
- Open-Meteo counts its free limit (10,000 places a day) **per IP address**. A free host can share its
  address with other apps that use up the limit. The app then says that the limit is reached. A paid
  Open-Meteo key (`OPEN_METEO_API_KEY`) or a host with its own IP address solves this.
- On very long trips, checkpoints share forecasts on a coarser grid to respect the weather API's rate
  limit. The app then shows a notice.
- Travel times are driving times, without the rest stops that hours-of-service rules require.
- The app supports a decision. It does not replace official road closures or the driver's judgment.

Data: © OpenStreetMap contributors, OpenMapTiles, OpenFreeMap, Open-Meteo (CC BY 4.0),
GeoNames (CC BY 4.0).
