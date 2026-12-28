import type { Checkpoint, RiskLevel, Route, RoutePath } from '../api';

type Position = [number, number];

/** Index of the last entry that is ≤ value (0 when there is none). */
function lastAtOrBelow(sorted: number[], value: number): number {
  let low = 0;
  let high = sorted.length - 1;
  while (low < high) {
    const middle = (low + high + 1) >> 1;
    if (sorted[middle] <= value) low = middle;
    else high = middle - 1;
  }
  return low;
}

/** Interpolate along the path, with either miles or seconds as the ruler. */
function locate(path: RoutePath, ruler: number[], value: number) {
  const last = ruler.length - 1;
  const index = Math.min(lastAtOrBelow(ruler, value), last - 1);
  const span = ruler[index + 1] - ruler[index];
  const share = span > 0 ? Math.min(1, Math.max(0, (value - ruler[index]) / span)) : 0;
  const mix = (a: number, b: number) => a + (b - a) * share;
  const from = path.coordinates[index];
  const to = path.coordinates[index + 1];
  return {
    index,
    position: [mix(from[0], to[0]), mix(from[1], to[1])] as Position,
    mile: mix(path.miles[index], path.miles[index + 1]),
  };
}

export const atSeconds = (path: RoutePath, seconds: number) => locate(path, path.seconds, seconds);
export const atMile = (path: RoutePath, mile: number) => locate(path, path.miles, mile);

export function slicePath(path: RoutePath, startMile: number, endMile: number): Position[] {
  const start = atMile(path, startMile);
  const end = atMile(path, endMile);
  return [start.position, ...path.coordinates.slice(start.index + 1, end.index + 1), end.position];
}

export interface Stretch {
  risk: RiskLevel | null;
  startMile: number;
  endMile: number;
}

/** Neighbouring checkpoints with the same risk become one stretch of road. */
export function riskStretches(checkpoints: Checkpoint[]): Stretch[] {
  const stretches: Stretch[] = [];
  for (const { risk, start_mile, end_mile } of checkpoints) {
    const last = stretches.at(-1);
    if (last && last.risk === risk) last.endMile = end_mile;
    else stretches.push({ risk, startMile: start_mile, endMile: end_mile });
  }
  return stretches;
}

export const checkpointAtMile = (route: Route, mile: number): Checkpoint =>
  route.checkpoints[
    lastAtOrBelow(
      route.checkpoints.map((checkpoint) => checkpoint.start_mile),
      mile,
    )
  ];

/** Driving seconds at a mile mark, the reverse of atSeconds. */
export function secondsAtMile(path: RoutePath, mile: number): number {
  const { index } = atMile(path, mile);
  const span = path.miles[index + 1] - path.miles[index];
  const share = span > 0 ? (mile - path.miles[index]) / span : 0;
  return path.seconds[index] + (path.seconds[index + 1] - path.seconds[index]) * Math.min(1, share);
}
