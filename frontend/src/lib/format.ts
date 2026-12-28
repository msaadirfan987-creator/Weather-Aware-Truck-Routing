import type { Checkpoint } from '../api';

const CLOCK = new Intl.DateTimeFormat('en-US', {
  weekday: 'short',
  hour: 'numeric',
  minute: '2-digit',
  timeZone: 'UTC',
});

/** "2026-01-31T08:30:00-06:00" → "Sat 8:30 AM", in the zone the string itself carries. */
export const localTime = (iso: string) => CLOCK.format(new Date(`${iso.slice(0, 16)}Z`)).replace(',', '');

/** Show a moment in the same UTC offset as another ISO string. */
export function timeInOffsetOf(iso: string, epochMs: number): string {
  const offsetMs = Date.parse(`${iso.slice(0, 16)}Z`) - Date.parse(iso.slice(0, 16) + iso.slice(19));
  return CLOCK.format(new Date(epochMs + offsetMs)).replace(',', '');
}

export function duration(seconds: number): string {
  const minutes = Math.round(seconds / 60);
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
}

export const miles = (value: number) => `${Math.round(value).toLocaleString('en-US')} mi`;

/** The condition that decided the risk of a checkpoint, in words. */
export function describeCause(checkpoint: Checkpoint): string {
  switch (checkpoint.cause) {
    case 'wind':
      return `${Math.round(checkpoint.wind_mph!)} mph wind${checkpoint.load_rule ? ' with this load' : ''}`;
    case 'rain':
      return `${checkpoint.rain_in_hr!.toFixed(2)} in/hr rain`;
    case 'snow':
      return `${checkpoint.snow_in_hr!.toFixed(1)} in/hr snow`;
    default:
      return checkpoint.risk === null ? 'Weather unknown' : 'Good conditions';
  }
}

/** Wall-clock time in a zone, in the format of <input type="datetime-local">. */
export function wallClock(timezone: string | undefined, epochMs: number): string {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-US', {
      timeZone: timezone,
      hourCycle: 'h23',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
      .formatToParts(epochMs)
      .map(({ type, value }) => [type, value]),
  );
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
}

export function zoneName(timezone: string): string {
  const part = new Intl.DateTimeFormat('en-US', { timeZone: timezone, timeZoneName: 'long' })
    .formatToParts()
    .find(({ type }) => type === 'timeZoneName');
  return part?.value ?? timezone;
}
