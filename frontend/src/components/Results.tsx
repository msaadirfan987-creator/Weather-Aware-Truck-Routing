import { memo, useEffect, useRef } from 'react';
import type { Checkpoint, Plan, Route } from '../api';
import { describeCause, duration, localTime, miles } from '../lib/format';
import { RISKS, riskStyle, UNKNOWN } from '../lib/risk';
import { RiskStrip } from './RiskStrip';

interface Props {
  plan: Plan;
  selectedId: string;
  onSelect: (id: string) => void;
  onCheckpoint: (checkpoint: Checkpoint) => void;
}

export const Results = memo(function Results({ plan, selectedId, onSelect, onCheckpoint }: Props) {
  const section = useRef<HTMLElement>(null);
  // On a phone the results start below the form, so bring them into view.
  useEffect(() => {
    if (matchMedia('(max-width: 900px)').matches) section.current?.scrollIntoView({ behavior: 'smooth' });
  }, [plan]);
  const longest = Math.max(...plan.routes.map((route) => route.distance_miles));
  return (
    <section ref={section} className="results" aria-label="Route comparison">
      <GuideSign plan={plan} />
      {plan.notices.map((notice) => (
        <p className="notice" key={notice}>
          {notice}
        </p>
      ))}
      {plan.routes.map((route) => (
        <RouteCard
          key={route.id}
          route={route}
          longest={longest}
          selected={route.id === selectedId}
          onSelect={onSelect}
          onCheckpoint={onCheckpoint}
        />
      ))}
      <p className="sources">
        Routing: {plan.sources.routing}. Weather: {plan.sources.weather}, updated hourly. Times are driving time without
        rest stops.
      </p>
    </section>
  );
});

/** The recommendation, as an overhead highway sign. */
function GuideSign({ plan }: { plan: Plan }) {
  const { recommendation, routes } = plan;
  const route = routes.find(({ id }) => id === recommendation.route)!;
  return (
    <div className={`guide-sign ${recommendation.status}`} role="status">
      <span className="exit-tab">{recommendation.status === 'no_go' ? 'All routes closed' : 'Recommended'}</span>
      <h2>{recommendation.headline}</h2>
      <p className="sign-route">
        <strong>{route.via}</strong>
        <span>
          {duration(route.duration_seconds)} · {miles(route.distance_miles)}
        </span>
      </p>
      <ul>
        {recommendation.reasons.map((reason) => (
          <li key={reason}>{reason}</li>
        ))}
      </ul>
    </div>
  );
}

interface CardProps {
  route: Route;
  longest: number;
  selected: boolean;
  onSelect: (id: string) => void;
  onCheckpoint: (checkpoint: Checkpoint) => void;
}

function RouteCard({ route, longest, selected, onSelect, onCheckpoint }: CardProps) {
  return (
    <article className={`route-card${selected ? ' selected' : ''}`}>
      <button type="button" className="route-head" aria-pressed={selected} onClick={() => onSelect(route.id)}>
        <span className="shield">{route.id}</span>
        <span className="route-name">
          <strong>{route.via}</strong>
          <span>
            {miles(route.distance_miles)}, arrives {localTime(route.arrival)} {route.arrival_zone}
          </span>
        </span>
        <span className="route-time">{duration(route.duration_seconds)}</span>
      </button>
      <RiskStrip route={route} scale={longest} ruler="miles" />
      <RiskMiles route={route} />
      <p className="summary">{route.summary}</p>
      {selected && (
        <details>
          <summary>{route.checkpoints.length} checkpoints</summary>
          <CheckpointTable checkpoints={route.checkpoints} onCheckpoint={onCheckpoint} />
        </details>
      )}
    </article>
  );
}

function RiskMiles({ route }: { route: Route }) {
  const rows = [
    ...RISKS.map((risk, level) => ({ ...risk, distance: route.risk_miles[level] })),
    { ...UNKNOWN, distance: route.unknown_miles },
  ];
  return (
    <ul className="risk-miles">
      {rows
        .filter(({ distance }) => distance > 0)
        .reverse()
        .map(({ label, color, distance }) => (
          <li key={label}>
            <i style={{ background: color }} />
            {label} <b>{miles(distance)}</b>
          </li>
        ))}
    </ul>
  );
}

function CheckpointTable({
  checkpoints,
  onCheckpoint,
}: {
  checkpoints: Checkpoint[];
  onCheckpoint: (checkpoint: Checkpoint) => void;
}) {
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            <th>Mile</th>
            <th>ETA</th>
            <th>Risk</th>
            <th>Wind mph</th>
            <th>Rain in/hr</th>
            <th>Snow in/hr</th>
          </tr>
        </thead>
        <tbody>
          {checkpoints.map((checkpoint) => (
            <tr key={checkpoint.mile}>
              <td>
                <button type="button" title="Show on the map" onClick={() => onCheckpoint(checkpoint)}>
                  {Math.round(checkpoint.mile)}
                </button>
              </td>
              <td>
                {localTime(checkpoint.eta)} {checkpoint.zone}
              </td>
              <td title={describeCause(checkpoint)}>
                <i style={{ background: riskStyle(checkpoint.risk).color }} />
                {riskStyle(checkpoint.risk).label}
              </td>
              <td>{checkpoint.wind_mph?.toFixed(0) ?? '–'}</td>
              <td>{checkpoint.rain_in_hr?.toFixed(2) ?? '–'}</td>
              <td>{checkpoint.snow_in_hr?.toFixed(1) ?? '–'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
