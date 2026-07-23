import { useEffect } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { ChartSpec, ResultSnapshot } from '../lib/types';
import { useVideoViewer, ViewVideoButton } from './VideoViewer';

const COLORS = ['#6f5f8f', '#3f8aa3', '#7c9a52', '#d39a55', '#b56b6a', '#9b96a6'];

export function ResultChart({
  chart,
  snapshot,
}: {
  chart: ChartSpec;
  snapshot: ResultSnapshot;
}) {
  const rows = snapshot.rows ?? [];
  if (!rows.length) return null;

  if (chart.type === 'stat') {
    const cols = snapshot.columns ?? Object.keys(rows[0] ?? {});
    const key = chart.value_key ?? cols[cols.length - 1];
    return (
      <div
        style={{
          padding: '20px 24px',
          borderRadius: 'var(--radius)',
          background: 'var(--pastel-blue)',
          display: 'inline-block',
        }}
      >
        <div style={{ fontSize: 30, fontWeight: 750, color: 'var(--blue-deep)' }}>
          {Number(rows[0][key]).toLocaleString()}
        </div>
        <div className="muted" style={{ fontSize: 13 }}>{key}</div>
      </div>
    );
  }

  const x = chart.x!;
  const y = chart.y!;

  if (chart.type === 'line') {
    const data = [...rows].reverse();
    return (
      <ResponsiveContainer width="100%" height={260}>
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
          <XAxis dataKey={x} tick={{ fontSize: 11 }} stroke="var(--ink-faint)" />
          <YAxis tick={{ fontSize: 11 }} stroke="var(--ink-faint)" />
          <Tooltip />
          <Line type="monotone" dataKey={y} stroke={COLORS[0]} strokeWidth={2.5} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    );
  }

  if (chart.type === 'grouped_bar' && chart.series) {
    const seriesKey = chart.series;
    const groups = Array.from(new Set(rows.map((r) => String(r[seriesKey]))));
    const byX: Record<string, any> = {};
    rows.forEach((r) => {
      const xv = String(r[x]);
      byX[xv] = byX[xv] ?? { [x]: xv };
      byX[xv][String(r[seriesKey])] = r[y];
    });
    const data = Object.values(byX);
    return (
      <ResponsiveContainer width="100%" height={300}>
        <BarChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
          <XAxis dataKey={x} tick={{ fontSize: 11 }} stroke="var(--ink-faint)" />
          <YAxis tick={{ fontSize: 11 }} stroke="var(--ink-faint)" />
          <Tooltip />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {groups.map((g, i) => (
            <Bar key={g} dataKey={g} fill={COLORS[i % COLORS.length]} radius={[4, 4, 0, 0]} />
          ))}
        </BarChart>
      </ResponsiveContainer>
    );
  }

  return (
    <ResponsiveContainer width="100%" height={Math.min(300, 60 + rows.length * 26)}>
      <BarChart data={rows} layout="vertical" margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis type="number" tick={{ fontSize: 11 }} stroke="var(--ink-faint)" />
        <YAxis type="category" dataKey={x} width={140} tick={{ fontSize: 11 }} stroke="var(--ink-faint)" />
        <Tooltip />
        <Bar dataKey={y} fill={COLORS[0]} radius={[0, 4, 4, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function ResultTable({ snapshot }: { snapshot: ResultSnapshot }) {
  const rows = snapshot.rows ?? [];
  const cols = snapshot.columns ?? (rows[0] ? Object.keys(rows[0]) : []);
  const { request } = useVideoViewer();

  // If the result carries a video_id column, offer to play each row's video.
  const videoCol = cols.find((c) => c.toLowerCase() === 'video_id');
  useEffect(() => {
    if (!videoCol) return;
    const ids = rows.map((r) => Number(r[videoCol])).filter((n) => Number.isFinite(n));
    if (ids.length) request(ids);
  }, [videoCol, rows, request]);

  if (!rows.length) return <div className="muted">No rows.</div>;

  const exportCsv = () => {
    const header = cols.join(',');
    const body = rows
      .map((r) => cols.map((c) => csvCell(r[c])).join(','))
      .join('\n');
    const blob = new Blob([header + '\n' + body], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'results.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="stack" style={{ gap: 8 }}>
      <div className="row spread">
        <span className="faint" style={{ fontSize: 12 }}>{rows.length} rows</span>
        <button className="btn btn-ghost btn-sm" onClick={exportCsv}>
          ↓ Export CSV
        </button>
      </div>
      <div style={{ overflow: 'auto', border: '1px solid var(--border)', borderRadius: 'var(--radius-sm)' }}>
        <table style={{ borderCollapse: 'collapse', width: '100%', fontSize: 13 }}>
          <thead>
            <tr>
              {cols.map((c) => (
                <th
                  key={c}
                  style={{
                    textAlign: 'left',
                    padding: '8px 12px',
                    background: 'var(--pastel-lavender)',
                    position: 'sticky',
                    top: 0,
                    fontWeight: 600,
                    whiteSpace: 'nowrap',
                  }}
                >
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 500).map((r, i) => (
              <tr key={i} style={{ borderTop: '1px solid var(--border)' }}>
                {cols.map((c) =>
                  c === videoCol && Number.isFinite(Number(r[c])) ? (
                    <td key={c} style={{ padding: '7px 12px', whiteSpace: 'nowrap' }}>
                      <span className="row" style={{ gap: 8, alignItems: 'center' }}>
                        {format(r[c])}
                        <ViewVideoButton id={Number(r[c])} />
                      </span>
                    </td>
                  ) : (
                    <td key={c} style={{ padding: '7px 12px', whiteSpace: 'nowrap' }}>
                      {format(r[c])}
                    </td>
                  )
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function format(v: any) {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'number') return v.toLocaleString();
  return String(v);
}

function csvCell(v: any) {
  if (v === null || v === undefined) return '';
  const s = String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}
