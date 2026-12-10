export interface ThermalReading {
  node_id: string;
  zone_id: string;
  temp_celsius: number;
}

export interface ZoneSummary {
  zone_id: string;
  avg_temp: number;
  peak_temp: number;
  node_count: number;
  status: 'nominal' | 'warm' | 'hot' | 'critical';
}

function thermalStatus(peak: number): ZoneSummary['status'] {
  if (peak >= 85) return 'critical';
  if (peak >= 78) return 'hot';
  return peak >= 70 ? 'warm' : 'nominal';
}

export function summarizeLatestReadings(readings: readonly ThermalReading[]): ZoneSummary[] {
  const seen = new Set<string>();
  const zones = new Map<string, { sum: number; peak: number; count: number }>();
  for (const { node_id, zone_id, temp_celsius } of readings) {
    // The source returns newest events first.
    if (!node_id || !zone_id || !Number.isFinite(temp_celsius) || seen.has(node_id)) {
      continue;
    }
    seen.add(node_id);
    const stats = zones.get(zone_id) ?? { sum: 0, peak: -Infinity, count: 0 };
    stats.sum += temp_celsius;
    stats.peak = Math.max(stats.peak, temp_celsius);
    stats.count++;
    zones.set(zone_id, stats);
  }
  return Array.from(zones, ([zone_id, { sum, peak, count }]) => ({
    zone_id,
    avg_temp: sum / count,
    peak_temp: peak,
    node_count: count,
    status: thermalStatus(peak),
  }));
}

export const DEMO_PUE = 1.13;
export const DEMO_ZONES = summarizeLatestReadings([
  { node_id: 'SIM-A1', zone_id: 'DEMO-A', temp_celsius: 66 },
  { node_id: 'SIM-A2', zone_id: 'DEMO-A', temp_celsius: 64 },
  { node_id: 'SIM-B1', zone_id: 'DEMO-B', temp_celsius: 74 },
  { node_id: 'SIM-B2', zone_id: 'DEMO-B', temp_celsius: 72 },
]);
