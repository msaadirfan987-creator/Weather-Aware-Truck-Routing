import { useEffect, useMemo, useRef, useState } from 'react';
import type { Heatmap, Plan } from '../api';
import { HeatField, mercatorX, mercatorY, type Metric } from '../lib/heat';
import { riskStyle } from '../lib/risk';
import { atMile, atSeconds, riskStretches, slicePath } from '../lib/track';

interface Props {
  plan: Plan | null;
  heatmap: Heatmap | null;
  selectedId: string;
  hour: number;
  metric: Metric;
  onSelect: (id: string) => void;
}

type Position = [number, number];
const BADGE_AT = [0.5, 0.38, 0.62];
const CLICK_REACH = 24;

/**
 * Routes, checkpoints, heatmap and truck on a plain 2D canvas. Used in browsers without
 * WebGL2, which the full map needs.
 */
export function SimpleMap({ plan, heatmap, selectedId, hour, metric, onSelect }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(canvas.current!);
    return () => observer.disconnect();
  }, []);

  const heat = useMemo(
    () => plan && heatmap && new HeatField(heatmap, plan.routes.map((route) => route.path.coordinates)),
    [plan, heatmap],
  );
  const project = useMemo(() => plan && fit(plan, size.width, size.height), [plan, size]);

  useEffect(() => {
    const element = canvas.current!;
    const ratio = window.devicePixelRatio || 1;
    element.width = size.width * ratio;
    element.height = size.height * ratio;
    const context = element.getContext('2d');
    if (!context || !plan || !project) return;
    context.scale(ratio, ratio);

    if (heat) {
      const offset = (Date.parse(plan.departure) - Date.parse(heatmap!.first_hour)) / 3_600_000;
      heat.draw(offset + hour, metric);
      const [left, top] = project(heat.corners[0]);
      const [right, bottom] = project(heat.corners[2]);
      context.drawImage(heat.canvas, left, top, right - left, bottom - top);
    }

    const stroke = (line: Position[], color: string, width: number) => {
      context.beginPath();
      for (const position of line) context.lineTo(...project(position));
      context.strokeStyle = color;
      context.lineWidth = width;
      context.stroke();
    };
    const dot = (position: Position, radius: number, color: string) => {
      context.beginPath();
      context.arc(...project(position), radius, 0, 2 * Math.PI);
      context.fillStyle = color;
      context.fill();
      context.strokeStyle = '#fff';
      context.lineWidth = 2;
      context.stroke();
    };
    context.lineJoin = 'round';
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    context.font = '800 16px Overpass, sans-serif';

    // The selected route comes last, on top of the others.
    const order = plan.routes.map((route, index) => ({ route, index }));
    order.sort((a, b) => Number(a.route.id === selectedId) - Number(b.route.id === selectedId));
    for (const { route, index } of order) {
      const selected = route.id === selectedId;
      stroke(route.path.coordinates, selected ? '#17211d' : '#fff', selected ? 9 : 6);
      for (const { risk, startMile, endMile } of riskStretches(route.checkpoints)) {
        stroke(slicePath(route.path, startMile, endMile), riskStyle(risk).color, selected ? 5.5 : 3);
      }
      for (const { lon, lat, risk } of route.checkpoints) dot([lon, lat], selected ? 5 : 3, riskStyle(risk).color);
      const badge = atMile(route.path, route.distance_miles * BADGE_AT[index]).position;
      dot(badge, 15, selected ? '#17211d' : '#6c7a73');
      context.fillStyle = '#fff';
      context.fillText(route.id, project(badge)[0], project(badge)[1] + 1);
      if (selected) dot(atSeconds(route.path, hour * 3600).position, 10, '#0b5d43');
    }
  }, [plan, heatmap, heat, project, size, selectedId, hour, metric]);

  const selectNearest = (event: React.MouseEvent) => {
    if (!plan || !project) return;
    const { left, top } = canvas.current!.getBoundingClientRect();
    const [x, y] = [event.clientX - left, event.clientY - top];
    const distances = plan.routes.map(({ id, path }) => ({
      id,
      distance: path.coordinates.reduce((best, position) => {
        const [px, py] = project(position);
        return Math.min(best, Math.hypot(px - x, py - y));
      }, Infinity),
    }));
    const nearest = distances.reduce((a, b) => (b.distance < a.distance ? b : a));
    if (nearest.distance < CLICK_REACH) onSelect(nearest.id);
  };

  return <canvas ref={canvas} className="simple-map" role="img" aria-label="Route map" onClick={selectNearest} />;
}

/** A projection that shows all routes, above the timeline. */
function fit(plan: Plan, width: number, height: number): (position: Position) => Position {
  const bounds = { left: 1, right: 0, top: 1, bottom: 0 };
  for (const { path } of plan.routes) {
    for (const [lon, lat] of path.coordinates) {
      const [x, y] = [mercatorX(lon), mercatorY(lat)];
      bounds.left = Math.min(bounds.left, x);
      bounds.right = Math.max(bounds.right, x);
      bounds.top = Math.min(bounds.top, y);
      bounds.bottom = Math.max(bounds.bottom, y);
    }
  }
  const padding = 50;
  const innerHeight = height - (width < 700 ? 0 : 200);
  const scale = Math.max(
    1,
    Math.min(
      (width - 2 * padding) / (bounds.right - bounds.left || 1e-6),
      (innerHeight - 2 * padding) / (bounds.bottom - bounds.top || 1e-6),
    ),
  );
  const [middleX, middleY] = [(bounds.left + bounds.right) / 2, (bounds.top + bounds.bottom) / 2];
  return ([lon, lat]) => [
    width / 2 + (mercatorX(lon) - middleX) * scale,
    innerHeight / 2 + (mercatorY(lat) - middleY) * scale,
  ];
}
