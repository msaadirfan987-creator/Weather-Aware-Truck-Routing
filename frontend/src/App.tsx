import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchHeatmap, fetchPlan, type Checkpoint, type Heatmap, type Plan, type PlanRequest } from './api';
import { MapView, type Focus } from './components/MapView';
import { Results } from './components/Results';
import { MAX_HOUR, Timeline } from './components/Timeline';
import { TripForm } from './components/TripForm';
import type { Metric } from './lib/heat';

export function App() {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [selectedId, setSelectedId] = useState('');
  const [heatmap, setHeatmap] = useState<Heatmap | null>(null);
  const [heatStatus, setHeatStatus] = useState('loading');
  const [heatAttempt, setHeatAttempt] = useState(0);
  const [hour, setHour] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [metric, setMetric] = useState<Metric>('risk');
  const [focus, setFocus] = useState<Focus | null>(null);
  const planRequest = useRef<AbortController | null>(null);

  const submit = async (request: PlanRequest) => {
    planRequest.current?.abort();
    const controller = (planRequest.current = new AbortController());
    setBusy(true);
    setError('');
    setPlaying(false);
    try {
      const result = await fetchPlan(request, controller.signal);
      setHeatmap(null);
      setFocus(null);
      setHour(0);
      setSelectedId(result.recommendation.route);
      setPlan(result);
    } catch (problem) {
      if (!controller.signal.aborted) setError((problem as Error).message);
    } finally {
      if (planRequest.current === controller) setBusy(false);
    }
  };

  // The heatmap loads after the routes, so that the recommendation shows first.
  useEffect(() => {
    if (!plan) return;
    const controller = new AbortController();
    setHeatStatus('loading');
    fetchHeatmap(plan, controller.signal)
      .then((data) => {
        setHeatmap(data);
        setHeatStatus('ready');
      })
      .catch((problem: Error) => {
        if (!controller.signal.aborted) setHeatStatus(problem.message);
      });
    return () => controller.abort();
  }, [plan, heatAttempt]);

  const showCheckpoint = useCallback(
    (checkpoint: Checkpoint) => {
      setPlaying(false);
      setFocus({ checkpoint });
      const hours = (Date.parse(checkpoint.eta) - Date.parse(plan!.departure)) / 3_600_000;
      setHour(Math.min(MAX_HOUR, Math.max(0, hours)));
    },
    [plan],
  );

  const route = plan?.routes.find(({ id }) => id === selectedId);
  return (
    <div className={plan ? 'app' : 'app empty'}>
      <main className="panel">
        <header>
          <img src="/favicon.svg" alt="" width="38" height="38" />
          <div>
            <h1>Clear Haul</h1>
            <p>Truck routes, ranked by the weather you will meet</p>
          </div>
        </header>
        <TripForm busy={busy} onSubmit={submit} />
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {plan && (
          <Results plan={plan} selectedId={selectedId} onSelect={setSelectedId} onCheckpoint={showCheckpoint} />
        )}
      </main>
      <div className="stage">
        <MapView
          plan={plan}
          heatmap={heatmap}
          selectedId={selectedId}
          hour={hour}
          metric={metric}
          focus={focus}
          onSelect={setSelectedId}
        />
        {!plan && (
          <aside className="welcome">
            <h2>Plan a trip to fill this map</h2>
            <ol>
              <li>Enter an origin and a destination, or choose a sample trip.</li>
              <li>Set the departure time and the load weight.</li>
              <li>Press Compare routes to see three routes, their weather risk and the 48-hour heatmap.</li>
            </ol>
          </aside>
        )}
        {plan && route && (
          <Timeline
            plan={plan}
            route={route}
            hour={hour}
            playing={playing}
            metric={metric}
            heatStatus={heatStatus}
            onHour={setHour}
            onPlaying={setPlaying}
            onMetric={setMetric}
            onRetryHeat={() => setHeatAttempt((attempt) => attempt + 1)}
          />
        )}
      </div>
    </div>
  );
}
