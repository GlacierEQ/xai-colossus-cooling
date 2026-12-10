import assert from 'node:assert/strict';
import { test } from 'node:test';
import { summarizeLatestReadings } from './thermal-zones.ts';

test('counts each node once using its newest valid reading', () => {
  const zones = summarizeLatestReadings([
    { node_id: 'n1', zone_id: 'A', temp_celsius: 70 },
    { node_id: 'n2', zone_id: 'A', temp_celsius: 86 },
    { node_id: 'n1', zone_id: 'B', temp_celsius: 99 },
    { node_id: 'n3', zone_id: 'B', temp_celsius: NaN },
  ]);
  assert.deepEqual(zones, [{
    zone_id: 'A', avg_temp: 78, peak_temp: 86, node_count: 2, status: 'critical',
  }]);
});

test('returns no zone summary when a feed has no valid readings', () => {
  assert.deepEqual(summarizeLatestReadings([
    { node_id: '', zone_id: 'A', temp_celsius: 70 },
    { node_id: 'n1', zone_id: '', temp_celsius: 75 },
  ]), []);
});
