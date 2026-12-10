import { NextResponse } from 'next/server';
import { createClient } from '@supabase/supabase-js';
import { DEMO_PUE, DEMO_ZONES, summarizeLatestReadings } from '../../../lib/thermal-zones';

export async function GET() {
  const url  = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key  = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;

  if (!url || !key) {
    return NextResponse.json({ source: 'demo', zones: DEMO_ZONES, pue: DEMO_PUE });
  }

  const supabase = createClient(url, key);
  const { data, error } = await supabase
    .from('colossus_thermal_events')
    .select('node_id, zone_id, temp_celsius')
    .order('timestamp', { ascending: false })
    .limit(500);

  if (error) {
    return NextResponse.json({ error: "Thermal data unavailable" }, { status: 502 });
  }

  return NextResponse.json({
    source: 'supabase',
    zones: summarizeLatestReadings(data ?? []),
  });
}
