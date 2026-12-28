import { memo, useEffect, useRef, useState } from 'react';
import {
  LngLatBounds,
  Map as MapLibreMap,
  Marker,
  NavigationControl,
  Popup,
  ScaleControl,
  setWorkerUrl,
  type CanvasSource,
  type GeoJSONSource,
  type LineLayerSpecification,
  type StyleSpecification,
} from 'maplibre-gl';
import type { Feature, FeatureCollection } from 'geojson';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import type { Checkpoint, Heatmap, Plan } from '../api';
import { describeCause, localTime } from '../lib/format';
import { HeatField, type Metric } from '../lib/heat';
import { riskStyle } from '../lib/risk';
import { SimpleMap } from './SimpleMap';
import { atMile, atSeconds, riskStretches, slicePath } from '../lib/track';

setWorkerUrl(workerUrl);

const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron';
/** Used when the tile server cannot be reached: the routes still work without a base map. */
const PLAIN_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#e4e9e5' } }],
};
/** Where the letter of each route sits, as a share of its length. */
const BADGE_AT = [0.5, 0.38, 0.62];

export interface Focus {
  checkpoint: Checkpoint;
}

interface Props {
  plan: Plan | null;
  heatmap: Heatmap | null;
  selectedId: string;
  hour: number;
  metric: Metric;
  focus: Focus | null;
  onSelect: (id: string) => void;
}

const collection = (features: Feature[]): FeatureCollection => ({ type: 'FeatureCollection', features });

export const MapView = memo(function MapView({ plan, heatmap, selectedId, hour, metric, focus, onSelect }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<MapLibreMap | null>(null);
  const [plain, setPlain] = useState(false);
  const [unsupported, setUnsupported] = useState(false);
  const [field, setField] = useState<{ heat: HeatField; startHour: number } | null>(null);
  const popup = useRef<Popup | null>(null);
  const truck = useRef<Marker | null>(null);
  const select = useRef(onSelect);
  select.current = onSelect;

  // Create the map once.
  useEffect(() => {
    let instance: MapLibreMap;
    try {
      instance = new MapLibreMap({
        container: container.current!,
        style: STYLE_URL,
        center: [-98.5, 39.6],
        zoom: 3.6,
        attributionControl: { compact: true },
        dragRotate: false,
        pitchWithRotate: false,
      });
    } catch {
      setUnsupported(true); // no WebGL2, for example with hardware acceleration off
      return;
    }
    instance.touchZoomRotate.disableRotation();
    instance.addControl(new NavigationControl({ showCompass: false }), 'top-right');
    instance.addControl(new ScaleControl({ unit: 'imperial' }), 'top-left');

    let ready = false;
    instance.on('style.load', () => {
      ready = true;
      addLayers(instance);
      setMap(instance);
    });
    instance.on('error', () => {
      if (ready) return; // a single missing tile
      ready = true;
      setPlain(true);
      instance.setStyle(PLAIN_STYLE);
    });
    for (const layer of ['routes-hit', 'checkpoints']) {
      instance.on('mouseenter', layer, () => (instance.getCanvas().style.cursor = 'pointer'));
      instance.on('mouseleave', layer, () => (instance.getCanvas().style.cursor = ''));
    }
    instance.on('click', (event) => {
      const features = instance.queryRenderedFeatures(event.point, { layers: ['checkpoints', 'routes-hit'] });
      const hit = features[0];
      if (!hit) return;
      select.current(hit.properties.route);
      if (hit.layer.id === 'checkpoints') showPopup(instance, popup, JSON.parse(hit.properties.checkpoint));
    });
    return () => {
      setMap(null);
      instance.remove();
    };
  }, []);

  // Routes and checkpoints.
  useEffect(() => {
    if (!map) return;
    const stretches: Feature[] = [];
    const points: Feature[] = [];
    for (const route of plan?.routes ?? []) {
      const selected = route.id === selectedId;
      for (const { risk, startMile, endMile } of riskStretches(route.checkpoints)) {
        stretches.push({
          type: 'Feature',
          properties: { route: route.id, selected, color: riskStyle(risk).color },
          geometry: { type: 'LineString', coordinates: slicePath(route.path, startMile, endMile) },
        });
      }
      for (const checkpoint of route.checkpoints) {
        points.push({
          type: 'Feature',
          properties: {
            route: route.id,
            selected,
            color: riskStyle(checkpoint.risk).color,
            risk: checkpoint.risk ?? 0,
            checkpoint,
          },
          geometry: { type: 'Point', coordinates: [checkpoint.lon, checkpoint.lat] },
        });
      }
    }
    map.getSource<GeoJSONSource>('routes')!.setData(collection(stretches));
    map.getSource<GeoJSONSource>('checkpoints')!.setData(collection(points));
  }, [map, plan, selectedId]);

  // Route letters.
  useEffect(() => {
    if (!map || !plan) return;
    const badges = plan.routes.map((route, index) => {
      const element = document.createElement('button');
      element.type = 'button';
      element.className = `shield map-shield${route.id === selectedId ? ' selected' : ''}`;
      element.textContent = route.id;
      element.setAttribute('aria-label', `Show route ${route.id}`);
      element.addEventListener('click', (event) => {
        event.stopPropagation();
        select.current(route.id);
      });
      const { position } = atMile(route.path, route.distance_miles * BADGE_AT[index]);
      return new Marker({ element }).setLngLat(position).addTo(map);
    });
    return () => badges.forEach((badge) => badge.remove());
  }, [map, plan, selectedId]);

  // Show the whole trip when a plan arrives.
  useEffect(() => {
    popup.current?.remove();
    if (!map || !plan) return;
    const bounds = new LngLatBounds();
    for (const route of plan.routes) for (const position of route.path.coordinates) bounds.extend(position);
    map.resize(); // on a phone the map was hidden until now
    const narrow = map.getContainer().clientWidth < 700;
    map.fitBounds(bounds, {
      padding: { top: 50, left: 40, right: 56, bottom: narrow ? 40 : 235 },
      duration: 900,
    });
  }, [map, plan]);

  // Prepare the heatmap once per data set.
  useEffect(() => {
    if (!map || !plan || !heatmap) return;
    const heat = new HeatField(
      heatmap,
      plan.routes.map((route) => route.path.coordinates),
    );
    map.addSource('heat', { type: 'canvas', canvas: heat.canvas, coordinates: heat.corners, animate: false });
    map.addLayer(
      {
        id: 'heat',
        type: 'raster',
        source: 'heat',
        paint: { 'raster-opacity': 0.9, 'raster-fade-duration': 0, 'raster-resampling': 'linear' },
      },
      firstLabelLayer(map),
    );
    const startHour = (Date.parse(plan.departure) - Date.parse(heatmap.first_hour)) / 3_600_000;
    setField({ heat, startHour });
    return () => {
      setField(null);
      if (map.getLayer('heat')) map.removeLayer('heat');
      if (map.getSource('heat')) map.removeSource('heat');
    };
  }, [map, plan, heatmap]);

  // Paint a moment of the forecast.
  useEffect(() => {
    if (!map || !field) return;
    field.heat.draw(field.startHour + hour, metric);
    // Upload the new pixels once, instead of on every frame of the map.
    const source = map.getSource<CanvasSource>('heat');
    source?.play();
    source?.pause();
  }, [map, field, hour, metric]);

  // Move the truck.
  const route = plan?.routes.find(({ id }) => id === selectedId);
  useEffect(() => {
    if (!map || !route) return;
    const element = document.createElement('div');
    element.className = 'truck';
    element.innerHTML =
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M1 5h13v11H1zM15 8h4l4 4.5V16h-8z"/><circle cx="6" cy="17.5" r="2.4"/><circle cx="18" cy="17.5" r="2.4"/></svg>';
    const marker = new Marker({ element }).setLngLat(route.path.coordinates[0]).addTo(map);
    truck.current = marker;
    return () => {
      marker.remove();
      truck.current = null;
    };
  }, [map, route]);
  useEffect(() => {
    if (route) truck.current?.setLngLat(atSeconds(route.path, hour * 3600).position);
  }, [map, route, hour]);

  // A checkpoint chosen in the table.
  useEffect(() => {
    if (!map || !focus) return;
    const { checkpoint } = focus;
    map.easeTo({ center: [checkpoint.lon, checkpoint.lat], zoom: Math.max(map.getZoom(), 8) });
    showPopup(map, popup, checkpoint);
  }, [map, focus]);

  if (unsupported) {
    return (
      <div className="map-frame">
        <SimpleMap {...{ plan, heatmap, selectedId, hour, metric, onSelect }} />
        <p className="map-note">
          Simple map: this browser has no WebGL2. For the full map, turn on hardware acceleration in its settings.
        </p>
      </div>
    );
  }
  return (
    <div className="map-frame">
      <div ref={container} className="map" role="region" aria-label="Route map" />
      {plain && <p className="map-note">The base map is unavailable. Routes and weather still work.</p>}
    </div>
  );
});

const firstLabelLayer = (map: MapLibreMap) =>
  map.getStyle().layers.find((layer) => layer.type === 'symbol' || layer.id === 'routes-casing')?.id;

function addLayers(map: MapLibreMap) {
  map.addSource('routes', { type: 'geojson', data: collection([]) });
  map.addSource('checkpoints', { type: 'geojson', data: collection([]) });
  const line: LineLayerSpecification['layout'] = {
    'line-cap': 'round',
    'line-join': 'round',
    'line-sort-key': ['case', ['get', 'selected'], 1, 0],
  };
  map.addLayer({
    id: 'routes-casing',
    type: 'line',
    source: 'routes',
    layout: line,
    paint: {
      'line-color': ['case', ['get', 'selected'], '#17211d', '#ffffff'],
      'line-width': ['case', ['get', 'selected'], 9, 5.5],
      'line-opacity': ['case', ['get', 'selected'], 1, 0.8],
    },
  });
  map.addLayer({
    id: 'routes-line',
    type: 'line',
    source: 'routes',
    layout: { ...line, 'line-cap': 'butt' },
    paint: {
      'line-color': ['get', 'color'],
      'line-width': ['case', ['get', 'selected'], 5.5, 3],
      'line-opacity': ['case', ['get', 'selected'], 1, 0.75],
    },
  });
  map.addLayer({
    id: 'routes-hit',
    type: 'line',
    source: 'routes',
    layout: line,
    paint: { 'line-color': '#000', 'line-opacity': 0, 'line-width': 20 },
  });
  map.addLayer({
    id: 'checkpoints',
    type: 'circle',
    source: 'checkpoints',
    // Riskier checkpoints are drawn above calmer ones.
    layout: { 'circle-sort-key': ['+', ['get', 'risk'], ['case', ['get', 'selected'], 10, 0]] },
    paint: {
      'circle-color': ['get', 'color'],
      'circle-stroke-color': '#fff',
      'circle-stroke-width': ['case', ['get', 'selected'], 2, 1],
      'circle-radius': [
        'interpolate',
        ['linear'],
        ['zoom'],
        4,
        ['case', ['get', 'selected'], 3.5, 1.5],
        8,
        ['case', ['get', 'selected'], 7.5, 5],
      ],
    },
  });
}

/** Built from text nodes only, so no value can turn into HTML. */
function showPopup(map: MapLibreMap, holder: React.RefObject<Popup | null>, checkpoint: Checkpoint) {
  const add = (parent: HTMLElement, tag: string, text: string) =>
    parent.appendChild(Object.assign(document.createElement(tag), { textContent: text }));
  const content = document.createElement('div');
  const { label, color } = riskStyle(checkpoint.risk);
  const heading = add(content, 'h3', label);
  heading.style.borderColor = color;
  add(content, 'p', describeCause(checkpoint));
  add(content, 'p', `Mile ${Math.round(checkpoint.mile)}, ${localTime(checkpoint.eta)} ${checkpoint.zone}`);
  if (checkpoint.risk !== null) {
    const list = content.appendChild(document.createElement('dl'));
    const gust = checkpoint.gust_mph ? `, gusts ${Math.round(checkpoint.gust_mph)}` : '';
    for (const [name, value] of [
      ['Wind', `${Math.round(checkpoint.wind_mph!)} mph${gust}`],
      ['Rain', `${checkpoint.rain_in_hr!.toFixed(2)} in/hr`],
      ['Snow', `${checkpoint.snow_in_hr!.toFixed(1)} in/hr`],
    ]) {
      add(list, 'dt', name);
      add(list, 'dd', value);
    }
  }
  holder.current?.remove();
  holder.current = new Popup({ offset: 12, maxWidth: '260px' })
    .setLngLat([checkpoint.lon, checkpoint.lat])
    .setDOMContent(content)
    .addTo(map);
}
