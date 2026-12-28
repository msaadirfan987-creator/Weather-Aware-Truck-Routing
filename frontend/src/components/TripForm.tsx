import { useEffect, useRef, useState } from 'react';
import type { Place, PlanRequest } from '../api';
import { wallClock, zoneName } from '../lib/format';
import { PlaceInput } from './PlaceInput';

const INTERVALS = [10, 25, 50];
const HOUR_MS = 3_600_000;
const MAX_DAYS_AHEAD = 10;
const MAX_LOAD_LB = 100_000;

const place = (label: string, lat: number, lon: number, timezone: string): Place => ({ label, lat, lon, timezone });
const DENVER = place('Denver, Colorado', 39.7392, -104.9849, 'America/Denver');
const SAMPLES: [Place, Place][] = [
  [place('Omaha, Nebraska', 41.2587, -95.9384, 'America/Chicago'), DENVER],
  [
    place('Chicago, Illinois', 41.8756, -87.6244, 'America/Chicago'),
    place('Minneapolis, Minnesota', 44.9773, -93.2655, 'America/Chicago'),
  ],
  [DENVER, place('Salt Lake City, Utah', 40.7596, -111.8868, 'America/Denver')],
];

const nextFullHour = (timezone?: string) =>
  wallClock(timezone, Math.ceil((Date.now() + 60_000) / HOUR_MS) * HOUR_MS);

/** The same rules as the server's risk.wind_breaks, in words. */
function loadHint(load: number): string {
  if (load > 40_000) return 'Above 40,000 lb: wind is Severe from 35 mph and No Travel from 45 mph.';
  if (load > 30_000) return 'Above 30,000 lb: wind is No Travel from 45 mph.';
  return 'Up to 30,000 lb: wind is No Travel from 55 mph.';
}

interface Props {
  busy: boolean;
  onSubmit: (request: PlanRequest) => void;
}

export function TripForm({ busy, onSubmit }: Props) {
  const [origin, setOrigin] = useState<Place | null>(null);
  const [destination, setDestination] = useState<Place | null>(null);
  const [departure, setDeparture] = useState(() => nextFullHour());
  const [load, setLoad] = useState('35000');
  const [interval, setInterval] = useState(25);
  const [problem, setProblem] = useState('');
  const departureEdited = useRef(false);

  // The departure is local time at the origin, so the default follows the origin.
  useEffect(() => {
    if (!departureEdited.current) setDeparture(nextFullHour(origin?.timezone));
  }, [origin]);

  const loadNumber = Number(load);
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!origin || !destination) {
      setProblem('Choose the origin and the destination from the suggestions.');
      return;
    }
    setProblem('');
    onSubmit({
      origin: { lat: origin.lat, lon: origin.lon },
      destination: { lat: destination.lat, lon: destination.lon },
      departure: departure.slice(0, 16),
      load_lb: loadNumber,
      interval_miles: interval,
    });
  };

  return (
    <form className="trip-form" onSubmit={submit}>
      <div className="places">
        <PlaceInput label="Origin" placeholder="City or address" place={origin} onChange={setOrigin} />
        <PlaceInput label="Destination" placeholder="City or address" place={destination} onChange={setDestination} />
        <button
          type="button"
          className="swap"
          aria-label="Swap origin and destination"
          disabled={!origin || !destination}
          onClick={() => {
            setOrigin(destination);
            setDestination(origin);
          }}
        >
          ⇅
        </button>
      </div>
      {!origin && !destination && (
        <div className="samples">
          <span>Try:</span>
          {SAMPLES.map(([from, to]) => (
            <button
              type="button"
              key={from.label + to.label}
              onClick={() => {
                setOrigin(from);
                setDestination(to);
              }}
            >
              {from.label.split(',')[0]} to {to.label.split(',')[0]}
            </button>
          ))}
        </div>
      )}
      <div className="pair">
        <div className="field">
          <label htmlFor="departure">Departure</label>
          <input
            id="departure"
            type="datetime-local"
            required
            value={departure}
            min={wallClock(origin?.timezone, Date.now() - HOUR_MS / 2)}
            max={wallClock(origin?.timezone, Date.now() + MAX_DAYS_AHEAD * 24 * HOUR_MS)}
            onChange={(event) => {
              departureEdited.current = true;
              setDeparture(event.target.value);
            }}
          />
          <p className="hint">{origin ? zoneName(origin.timezone) : 'Local time at the origin'}</p>
        </div>
        <div className="field">
          <label htmlFor="load">Load weight (lb)</label>
          <input
            id="load"
            type="number"
            required
            inputMode="numeric"
            min={0}
            max={MAX_LOAD_LB}
            step={1}
            value={load}
            onChange={(event) => setLoad(event.target.value)}
          />
        </div>
      </div>
      <p className="hint load-hint">{loadHint(loadNumber)}</p>
      <fieldset className="intervals">
        <legend>Check the weather every</legend>
        {INTERVALS.map((value) => (
          <label key={value} className={value === interval ? 'on' : ''}>
            <input
              type="radio"
              name="interval"
              value={value}
              checked={value === interval}
              onChange={() => setInterval(value)}
            />
            {value} mi
          </label>
        ))}
      </fieldset>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      <button type="submit" className="primary" disabled={busy}>
        {busy ? 'Checking roads and weather…' : 'Compare routes'}
      </button>
    </form>
  );
}
