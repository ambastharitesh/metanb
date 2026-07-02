import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '../lib/api';
import type { FilterSpec } from '../lib/types';
import { FilterPanel } from '../components/FilterPanel';
import { ResultChart, ResultTable } from '../components/ResultView';

const GROUP_OPTIONS = [
  'client_name',
  'country',
  'gender',
  'fielding_type',
  'retailer',
  'category',
  'trip_mission',
  'findability',
  'organization',
  'variety',
  'planned_vs_actual',
  'category_barriers',
];

export function Explore() {
  const [spec, setSpec] = useState<FilterSpec>({ filters: {} });
  const [groupBy, setGroupBy] = useState<string>('category');
  const [timeBucket, setTimeBucket] = useState<string>('');

  const agg = useMutation({
    mutationFn: async () => {
      const body: any = { filter_spec: spec, metric: 'count', group_by: timeBucket ? [] : [groupBy] };
      if (timeBucket) body.time_bucket = timeBucket;
      return (await api.post('/videos/aggregate', body)).data;
    },
  });
  const grid = useMutation({
    mutationFn: async () =>
      (await api.post('/videos/query', { filter_spec: spec, limit: 100 })).data,
  });

  const run = () => {
    agg.mutate();
    grid.mutate();
  };

  const aggSnapshot = agg.data
    ? { sql: '', columns: agg.data.data[0] ? Object.keys(agg.data.data[0]) : [], rows: agg.data.data }
    : null;
  const chartSpec = aggSnapshot
    ? timeBucket
      ? { type: 'line' as const, x: 'bucket', y: 'count' }
      : { type: 'bar' as const, x: groupBy, y: 'count' }
    : null;

  return (
    <div style={{ display: 'flex', height: '100vh' }}>
      <aside
        style={{
          width: 320,
          borderRight: '1px solid var(--border)',
          padding: 24,
          overflow: 'auto',
          background: 'var(--surface)',
        }}
      >
        <h2 style={{ fontSize: 17, marginBottom: 16 }}>Filters</h2>
        <FilterPanel value={spec} onChange={setSpec} />
        <button className="btn btn-primary" style={{ width: '100%', marginTop: 20 }} onClick={run}>
          Apply
        </button>
      </aside>

      <div style={{ flex: 1, overflow: 'auto', padding: '32px' }}>
        <h1 style={{ fontSize: 24, marginBottom: 4 }}>Explore data</h1>
        <p className="muted" style={{ marginBottom: 20 }}>
          Slice the full video dataset and visualize breakdowns.
        </p>

        <div className="card" style={{ padding: 20, marginBottom: 20 }}>
          <div className="row" style={{ marginBottom: 16, flexWrap: 'wrap' }}>
            <div>
              <label className="label">Group by</label>
              <select
                className="select"
                style={{ width: 200 }}
                value={timeBucket ? '' : groupBy}
                onChange={(e) => {
                  setGroupBy(e.target.value);
                  setTimeBucket('');
                }}
              >
                {GROUP_OPTIONS.map((g) => (
                  <option key={g} value={g}>
                    {g}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">Or trend over time</label>
              <select className="select" style={{ width: 160 }} value={timeBucket} onChange={(e) => setTimeBucket(e.target.value)}>
                <option value="">— off —</option>
                <option value="month">Monthly</option>
                <option value="week">Weekly</option>
                <option value="year">Yearly</option>
              </select>
            </div>
          </div>

          {agg.isPending && <div className="spinner" />}
          {chartSpec && aggSnapshot && aggSnapshot.rows.length > 0 && (
            <ResultChart chart={chartSpec} snapshot={aggSnapshot} />
          )}
          {agg.data && aggSnapshot?.rows.length === 0 && <p className="muted">No matching videos.</p>}
        </div>

        {grid.data && (
          <div className="card" style={{ padding: 20 }}>
            <div className="row spread" style={{ marginBottom: 12 }}>
              <h3 style={{ fontSize: 15 }}>Matching videos</h3>
              <span className="faint" style={{ fontSize: 12 }}>
                {grid.data.total.toLocaleString()} total
              </span>
            </div>
            <ResultTable snapshot={{ sql: '', columns: Object.keys(grid.data.items[0] ?? {}), rows: grid.data.items }} />
          </div>
        )}

        {!agg.data && !grid.data && (
          <div className="card" style={{ padding: 40, textAlign: 'center', background: 'var(--pastel-peach)', border: 'none' }}>
            <p className="muted">Set filters and click Apply to explore the data.</p>
          </div>
        )}
      </div>
    </div>
  );
}
