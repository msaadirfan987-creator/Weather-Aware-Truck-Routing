import { describe, expect, it } from 'vitest';
import type { Breaks, Checkpoint, RoutePath } from '../api';
import { duration, localTime, timeInOffsetOf, wallClock } from './format';
import { riskPosition } from './risk';
import { atMile, atSeconds, riskStretches, secondsAtMile, slicePath } from './track';

describe('riskPosition', () => {
  const light: Breaks = [25, 35, 45, 55];
  const heavy: Breaks = [25, 35, 35, 45]; // load above 40,000 lb

  it.each([
    [24.9, 0], [25, 1], [34.9, 1], [35, 2], [45, 3], [55, 4], [200, 5],
  ])('light load: %s mph', (wind, level) => expect(Math.floor(riskPosition(wind, light))).toBe(level));

  it.each([
    [34.9, 1], [35, 3], [44.9, 3], [45, 4],
  ])('heavy load: %s mph', (wind, level) => expect(Math.floor(riskPosition(wind, heavy))).toBe(level));
});

describe('track', () => {
  const path: RoutePath = {
    coordinates: [[-100, 40], [-99, 40], [-98, 41]],
    miles: [0, 50, 150],
    seconds: [0, 6000, 12000],
  };

  it('moves by time and by distance', () => {
    expect(atSeconds(path, 9000)).toMatchObject({ mile: 100, position: [-98.5, 40.5] });
    expect(atMile(path, 25).position).toEqual([-99.5, 40]);
    expect(secondsAtMile(path, 100)).toBe(9000);
  });

  it('stays on the route before departure and after arrival', () => {
    expect(atSeconds(path, -5).position).toEqual([-100, 40]);
    expect(atSeconds(path, 1e6).position).toEqual([-98, 41]);
  });

  it('slices between vertices', () => {
    expect(slicePath(path, 25, 100)).toEqual([[-99.5, 40], [-99, 40], [-98.5, 40.5]]);
  });

  it('merges neighbours with the same risk', () => {
    const at = (start_mile: number, end_mile: number, risk: number | null) =>
      ({ start_mile, end_mile, risk }) as Checkpoint;
    expect(riskStretches([at(0, 5, 0), at(5, 15, 0), at(15, 25, 2), at(25, 30, null)])).toEqual([
      { risk: 0, startMile: 0, endMile: 15 },
      { risk: 2, startMile: 15, endMile: 25 },
      { risk: null, startMile: 25, endMile: 30 },
    ]);
  });
});

describe('format', () => {
  it('shows times in the zone of the place, not of the browser', () => {
    expect(localTime('2026-01-31T08:30:00-06:00')).toBe('Sat 8:30 AM');
    expect(timeInOffsetOf('2026-01-31T08:30:00-07:00', Date.UTC(2026, 0, 31, 20, 0))).toBe('Sat 1:00 PM');
    expect(wallClock('America/Denver', Date.UTC(2026, 0, 31, 5, 0))).toBe('2026-01-30T22:00');
  });

  it('formats durations', () => {
    expect(duration(3600 * 8 + 60 * 5)).toBe('8 h 5 min');
    expect(duration(59 * 60)).toBe('59 min');
    expect(duration(3599)).toBe('1 h 0 min');
  });
});
