import { useEffect } from 'react';
import type { Plan, Route } from '../api';
import { describeCause, timeInOffsetOf } from '../lib/format';
import type { Metric } from '../lib/heat';
import { RISKS, riskStyle } from '../lib/risk';
import { atSeconds, checkpointAtMile } from '../lib/track';
import { RiskStrip } from './RiskStrip';

export const MAX_HOUR = 48;
const HOURS_PER_SECOND = 3.5;
const TICKS = [0, 6, 12, 18, 24, 30, 36, 42, 48];
const METRICS: { id: Metric; label: string }[] = [
  { id: 'risk', label: 'Risk' },
  { id: 'wind', label: 'Wind' },
  { id: 'rain', label: 'Rain' },
  { id: 'snow', label: 'Snow' },
];

interface Props {
  plan: Plan;
  route: Route;
  hour: number;
  playing: boolean;
  metric: Metric;
  heatStatus: 'loading' | 'ready' | string;
  onHour: (update: number | ((hour: number) => number)) => void;
  onPlaying: (playing: boolean) => void;
  onMetric: (metric: Metric) => void;
  onRetryHeat: () => void;
}

/** Forecast slider, 0–48 hours after departure. Moves the weather and the truck. */
export function Timeline(props: Props) {
  const { plan, route, hour, playing, metric, heatStatus, onHour, onPlaying, onMetric, onRetryHeat } = props;

  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    let last = performance.now();
    const step = (now: number) => {
      const elapsed = Math.min(now - last, 100) / 1000;
      last = now;
      onHour((current) => Math.min(MAX_HOUR, current + elapsed * HOURS_PER_SECOND));
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, onHour]);

  useEffect(() => {
    if (hour >= MAX_HOUR) onPlaying(false);
  }, [hour, onPlaying]);

  const seconds = hour * 3600;
  const arrived = seconds >= route.duration_seconds;
  const { mile } = atSeconds(route.path, seconds);
  const checkpoint = checkpointAtMile(route, mile);
  const clock = `${timeInOffsetOf(checkpoint.eta, Date.parse(plan.departure) + seconds * 1000)} ${checkpoint.zone}`;
  const position = arrived
    ? 'Truck has arrived'
    : `Truck at mile ${Math.round(mile)}: ${riskStyle(checkpoint.risk).label}, ${describeCause(checkpoint).toLowerCase()}`;

  return (
    <section className="timeline" aria-label="Forecast timeline">
      <div className="timeline-top">
        <button
          type="button"
          className="play"
          aria-label={playing ? 'Pause' : 'Play forecast'}
          onClick={() => {
            if (!playing && hour >= MAX_HOUR) onHour(0);
            onPlaying(!playing);
          }}
        >
          <svg viewBox="0 0 20 20" aria-hidden="true">
            <path d={playing ? 'M5 3h4v14H5zM11 3h4v14h-4z' : 'M5 2.5v15l12-7.5z'} />
          </svg>
        </button>
        <div className="readout">
          <strong>{clock}</strong>
          <span>{position}</span>
        </div>
        <div className="metrics" role="group" aria-label="Heatmap layer">
          {METRICS.map(({ id, label }) => (
            <button type="button" key={id} aria-pressed={metric === id} onClick={() => onMetric(id)}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="slider">
        <RiskStrip route={route} scale={MAX_HOUR * 3600} ruler="seconds" />
        <input
          type="range"
          min={0}
          max={MAX_HOUR}
          step={0.05}
          value={hour}
          aria-label="Hours after departure"
          aria-valuetext={`${hour.toFixed(1)} hours after departure, ${clock}`}
          onChange={(event) => {
            onPlaying(false);
            onHour(Number(event.target.value));
          }}
          onKeyDown={(event) => {
            // One hour per key press; the fine step is for dragging.
            const step = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[event.key];
            if (!step) return;
            event.preventDefault();
            onPlaying(false);
            onHour((current) => Math.min(MAX_HOUR, Math.max(0, Math.round(current) + step)));
          }}
        />
        <div className="ticks" aria-hidden="true">
          {TICKS.map((tick) => (
            <span key={tick} style={{ left: `${(tick / MAX_HOUR) * 100}%` }}>
              {tick ? `+${tick} h` : 'Depart'}
            </span>
          ))}
        </div>
      </div>
      <div className="legend">
        {RISKS.map(({ label, color }) => (
          <span key={label}>
            <i style={{ background: color }} />
            {label}
          </span>
        ))}
        {heatStatus === 'loading' && <em role="status">Loading the heatmap…</em>}
        {heatStatus !== 'loading' && heatStatus !== 'ready' && (
          <em role="alert">
            Heatmap: {heatStatus}{' '}
            <button type="button" onClick={onRetryHeat}>
              Retry
            </button>
          </em>
        )}
      </div>
    </section>
  );
}
