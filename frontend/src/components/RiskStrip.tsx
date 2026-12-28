import type { Route } from '../api';
import { miles } from '../lib/format';
import { riskStyle } from '../lib/risk';
import { riskStretches, secondsAtMile } from '../lib/track';

interface Props {
  route: Route;
  /** Length of the full strip: miles when comparing routes, seconds on the timeline. */
  scale: number;
  ruler: 'miles' | 'seconds';
}

/** The route as a straight bar, colored by risk. */
export function RiskStrip({ route, scale, ruler }: Props) {
  const measure = (mile: number) => (ruler === 'miles' ? mile : secondsAtMile(route.path, mile));
  return (
    <div className="strip" aria-hidden="true">
      {riskStretches(route.checkpoints).map(({ risk, startMile, endMile }) => {
        const start = measure(startMile);
        if (start >= scale) return null;
        const { label, color } = riskStyle(risk);
        return (
          <span
            key={startMile}
            title={`${label}, mile ${Math.round(startMile)} to ${miles(endMile)}`}
            style={{
              left: `${(start / scale) * 100}%`,
              width: `${((Math.min(measure(endMile), scale) - start) / scale) * 100}%`,
              background: color,
            }}
          />
        );
      })}
    </div>
  );
}
