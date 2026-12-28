/** Types and calls for the Django API. */

export type RiskLevel = 0 | 1 | 2 | 3 | 4;

export interface Place {
  label: string;
  lat: number;
  lon: number;
  timezone: string;
}

export interface Checkpoint {
  mile: number;
  start_mile: number;
  end_mile: number;
  lat: number;
  lon: number;
  eta: string;
  zone: string;
  risk: RiskLevel | null;
  cause: 'wind' | 'rain' | 'snow' | null;
  load_rule: boolean;
  wind_mph: number | null;
  gust_mph: number | null;
  rain_in_hr: number | null;
  snow_in_hr: number | null;
}

export interface RoutePath {
  coordinates: [number, number][];
  miles: number[];
  seconds: number[];
}

export interface Route {
  id: string;
  via: string;
  distance_miles: number;
  duration_seconds: number;
  arrival: string;
  arrival_zone: string;
  summary: string;
  worst_risk: RiskLevel | null;
  average_risk: number;
  risk_miles: number[];
  unknown_miles: number;
  path: RoutePath;
  checkpoints: Checkpoint[];
}

export interface Plan {
  departure: string;
  load_lb: number;
  interval_miles: number;
  routes: Route[];
  recommendation: {
    route: string;
    status: 'go' | 'caution' | 'no_go';
    headline: string;
    reasons: string[];
  };
  notices: string[];
  sources: { routing: string; weather: string; weather_grid_degrees: number };
}

type HourlyRows = (number | null)[][];
export type Breaks = [number, number, number, number];

export interface Heatmap {
  first_hour: string;
  hours: number;
  grid_degrees: number;
  radius_miles: number;
  nodes: [number, number][];
  wind: HourlyRows;
  rain: HourlyRows;
  snow: HourlyRows;
  breaks: { wind: Breaks; rain: Breaks; snow: Breaks };
}

export interface PlanRequest {
  origin: Pick<Place, 'lat' | 'lon'>;
  destination: Pick<Place, 'lat' | 'lon'>;
  departure: string;
  load_lb: number;
  interval_miles: number;
}

async function call<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, init);
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new Error('The server cannot be reached. Check your connection and try again.');
  }
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) throw new Error(body?.error ?? 'The server had a problem. Please try again.');
  return body as T;
}

const post = <T>(path: string, body: unknown, signal: AbortSignal) =>
  call<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });

export const searchPlaces = (query: string, signal: AbortSignal) =>
  call<{ places: Place[] }>(`geocode?q=${encodeURIComponent(query)}`, { signal }).then((body) => body.places);

export const fetchPlan = (request: PlanRequest, signal: AbortSignal) => post<Plan>('plan', request, signal);

const MAX_PATH_POINTS = 280;

export function fetchHeatmap(plan: Plan, signal: AbortSignal) {
  const paths = plan.routes.map(({ path: { coordinates } }) => {
    const step = Math.max(1, (coordinates.length - 1) / (MAX_PATH_POINTS - 1));
    const count = Math.min(coordinates.length, MAX_PATH_POINTS);
    return Array.from({ length: count }, (_, i) => coordinates[Math.min(coordinates.length - 1, Math.round(i * step))]);
  });
  return post<Heatmap>('heatmap', { paths, start: plan.departure, load_lb: plan.load_lb }, signal);
}
