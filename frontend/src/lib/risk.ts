import type { Breaks, RiskLevel } from '../api';

/** Risk levels look like road signs: green, yellow, orange, red, and purple for closed. */
export const RISKS = [
  { label: 'Low', color: '#2f8f5b' },
  { label: 'Moderate', color: '#f0b61a' },
  { label: 'High', color: '#e0691c' },
  { label: 'Severe', color: '#bf1f2b' },
  { label: 'No Travel', color: '#4a1650' },
] as const;

export const UNKNOWN = { label: 'No forecast', color: '#8b9691' } as const;

export const riskStyle = (risk: RiskLevel | null) => (risk === null ? UNKNOWN : RISKS[risk]);

/**
 * Position of a value on the risk scale: 0–1 is Low, 1–2 Moderate, … 4–5 No Travel.
 * The fraction tells how far the value is inside its level. The breaks come from the
 * server, already adjusted for the load, and two of them can be equal.
 */
export function riskPosition(value: number, breaks: Breaks): number {
  let lower = 0;
  for (let level = 0; level < 4; level++) {
    const upper = breaks[level];
    if (value < upper) return level + (value - lower) / (upper - lower);
    lower = upper;
  }
  return 4 + Math.min(1, (value - lower) / lower);
}
