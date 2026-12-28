import type { Heatmap } from '../api';
import { RISKS, riskPosition } from './risk';

/**
 * Draws the weather around the routes to a small canvas, which the map stretches over
 * the corridor.
 *
 * Everything that does not change with time (which grid nodes influence which pixel, and
 * how strongly) is computed once. A slider step is then only a weighted sum per pixel,
 * a few milliseconds, so the slider can animate at the full frame rate.
 *
 * Raw wind, rain and snow are interpolated first and classified after that. The colors
 * therefore follow the same thresholds and load rules as the checkpoints.
 */

export type Metric = 'risk' | 'wind' | 'rain' | 'snow';
const VARIABLES = ['wind', 'rain', 'snow'] as const;

const LONG_SIDE = 440; // canvas pixels
const KERNEL_WIDTH = 0.6; // in grid steps
const KERNEL_REACH = 1.7; // in grid steps
const STEPS_PER_LEVEL = 64;
const EARTH_CIRCUMFERENCE_MILES = 24_901;

export const mercatorX = (lon: number) => (lon + 180) / 360;
export const mercatorY = (lat: number) =>
  (1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2;
const longitude = (x: number) => x * 360 - 180;
const latitude = (y: number) => (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI;

type Corner = [number, number];

export class HeatField {
  readonly canvas = document.createElement('canvas');
  /** Top left, top right, bottom right, bottom left, as MapLibre expects. */
  readonly corners: [Corner, Corner, Corner, Corner];

  private readonly context: CanvasRenderingContext2D;
  private readonly image: ImageData;
  /** Pixels inside the corridor, their opacity, and their share of the node weights. */
  private readonly pixels: Uint32Array;
  private readonly opacity: Float32Array;
  private readonly offsets: Uint32Array;
  private readonly nodeIndex: Uint16Array;
  private readonly nodeWeight: Float32Array;

  constructor(
    private readonly data: Heatmap,
    paths: [number, number][][],
  ) {
    const middleLat = data.nodes.reduce((sum, [, lat]) => sum + lat, 0) / data.nodes.length;
    const milesPerUnit = EARTH_CIRCUMFERENCE_MILES * Math.cos((middleLat * Math.PI) / 180);
    const radius = data.radius_miles / milesPerUnit;

    const xs = paths.flatMap((path) => path.map(([lon]) => mercatorX(lon)));
    const ys = paths.flatMap((path) => path.map(([, lat]) => mercatorY(lat)));
    const [left, right] = [min(xs) - radius, max(xs) + radius];
    const [top, bottom] = [min(ys) - radius, max(ys) + radius];
    const scale = LONG_SIDE / Math.max(right - left, bottom - top);
    const width = Math.ceil((right - left) * scale);
    const height = Math.ceil((bottom - top) * scale);

    this.canvas.width = width;
    this.canvas.height = height;
    this.context = this.canvas.getContext('2d')!;
    this.image = this.context.createImageData(width, height);
    const [west, north] = [longitude(left), latitude(top)];
    const [east, south] = [longitude(left + width / scale), latitude(top + height / scale)];
    this.corners = [
      [west, north],
      [east, north],
      [east, south],
      [west, south],
    ];

    const toPixel = ([lon, lat]: [number, number]): Corner => [
      (mercatorX(lon) - left) * scale,
      (mercatorY(lat) - top) * scale,
    ];
    const mask = corridorMask(paths.map((path) => path.map(toPixel)), width, height, radius * scale);

    const pixels: number[] = [];
    const opacity: number[] = [];
    const offsets: number[] = [0];
    const nodeIndex: number[] = [];
    const nodeWeight: number[] = [];
    const nodes = data.nodes.map(toPixel);
    // The grid is regular in degrees, so its step differs in x and y on the map.
    const stepX = (data.grid_degrees / 360) * scale;
    const stepY = stepX / Math.cos((middleLat * Math.PI) / 180);
    for (let pixel = 0; pixel < mask.length; pixel++) {
      if (mask[pixel] < 0.01) continue;
      const x = (pixel % width) + 0.5;
      const y = Math.floor(pixel / width) + 0.5;
      const before = nodeIndex.length;
      nodes.forEach(([nodeX, nodeY], node) => {
        const squared = ((x - nodeX) / stepX) ** 2 + ((y - nodeY) / stepY) ** 2;
        if (squared > KERNEL_REACH ** 2) return;
        nodeIndex.push(node);
        nodeWeight.push(Math.exp(-squared / (2 * KERNEL_WIDTH ** 2)));
      });
      if (nodeIndex.length === before) continue;
      pixels.push(pixel);
      opacity.push(mask[pixel]);
      offsets.push(nodeIndex.length);
    }
    this.pixels = Uint32Array.from(pixels);
    this.opacity = Float32Array.from(opacity);
    this.offsets = Uint32Array.from(offsets);
    this.nodeIndex = Uint16Array.from(nodeIndex);
    this.nodeWeight = Float32Array.from(nodeWeight);
  }

  /** Paint the weather at a moment. ``hour`` counts from the first hour of the data. */
  draw(hour: number, metric: Metric): void {
    const active = VARIABLES.filter((variable) => metric === 'risk' || metric === variable);
    const layers = active.map((variable) => ({
      values: this.nodeValues(variable, hour),
      breaks: this.data.breaks[variable],
    }));
    const target = this.image.data;
    for (let i = 0; i < this.pixels.length; i++) {
      let position = -1;
      for (const { values, breaks } of layers) {
        let sum = 0;
        let total = 0;
        for (let k = this.offsets[i]; k < this.offsets[i + 1]; k++) {
          const value = values[this.nodeIndex[k]];
          if (value !== value) continue; // NaN: this node has no forecast
          sum += value * this.nodeWeight[k];
          total += this.nodeWeight[k];
        }
        if (total > 0) position = Math.max(position, riskPosition(sum / total, breaks));
      }
      const pixel = this.pixels[i] * 4;
      if (position < 0) {
        target[pixel + 3] = 0;
        continue;
      }
      const color = Math.min(COLORS.length / 4 - 1, Math.floor(position * STEPS_PER_LEVEL)) * 4;
      target[pixel] = COLORS[color];
      target[pixel + 1] = COLORS[color + 1];
      target[pixel + 2] = COLORS[color + 2];
      target[pixel + 3] = COLORS[color + 3] * this.opacity[i];
    }
    this.context.putImageData(this.image, 0, 0);
  }

  private nodeValues(variable: (typeof VARIABLES)[number], hour: number): Float32Array {
    const index = Math.max(0, Math.min(this.data.hours - 1, Math.floor(hour)));
    const next = Math.min(this.data.hours - 1, index + 1);
    const share = Math.min(1, Math.max(0, hour - index));
    return Float32Array.from(this.data[variable], (row) => {
      const from = row[index];
      if (from === null) return NaN;
      return from + ((row[next] ?? from) - from) * share;
    });
  }
}

const min = (values: number[]) => values.reduce((a, b) => Math.min(a, b));
const max = (values: number[]) => values.reduce((a, b) => Math.max(a, b));

/** Opacity per pixel: 1 near the roads, fading to 0 at the corridor's edge. */
function corridorMask(lines: Corner[][], width: number, height: number, radius: number): Float32Array {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d', { willReadFrequently: true })!;
  context.lineCap = context.lineJoin = 'round';
  const rings = 14;
  for (let ring = 0; ring < rings; ring++) {
    // Widest first; every narrower stroke paints a higher opacity over it.
    const share = (ring + 1) / rings;
    context.lineWidth = 2 * radius * (1 - 0.6 * (ring / (rings - 1)));
    context.strokeStyle = `rgb(${Math.round(255 * share)} 0 0)`;
    context.beginPath();
    for (const line of lines) line.forEach(([x, y], i) => (i ? context.lineTo(x, y) : context.moveTo(x, y)));
    context.stroke();
  }
  const { data } = context.getImageData(0, 0, width, height);
  return Float32Array.from({ length: width * height }, (_, i) => data[i * 4] / 255);
}

/**
 * Color table over the risk scale. Most of a level has its own color; the last part
 * blends into the next level, so that the map has no hard edges.
 */
const COLORS = (() => {
  const blendFrom = 0.7;
  const alphas = [70, 165, 185, 200, 215];
  const levels = RISKS.map(({ color }, i) => [
    ...[1, 3, 5].map((at) => parseInt(color.slice(at, at + 2), 16)),
    alphas[i],
  ]);
  const table = new Uint8ClampedArray(levels.length * STEPS_PER_LEVEL * 4);
  for (let step = 0; step < table.length / 4; step++) {
    const level = Math.floor(step / STEPS_PER_LEVEL);
    const inside = (step % STEPS_PER_LEVEL) / STEPS_PER_LEVEL;
    const blend = Math.max(0, (inside - blendFrom) / (1 - blendFrom));
    const next = levels[Math.min(level + 1, levels.length - 1)];
    levels[level].forEach((channel, c) => {
      table[step * 4 + c] = channel + (next[c] - channel) * blend;
    });
    // Calm weather is almost transparent.
    if (level === 0) table[step * 4 + 3] = Math.max(table[step * 4 + 3] * Math.max(blend, 0.35 + 0.65 * inside), 24);
  }
  return table;
})();
