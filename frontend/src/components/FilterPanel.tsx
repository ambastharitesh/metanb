import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../lib/api';
import type { FacetValue, FilterSpec } from '../lib/types';
import { MultiSelect } from './MultiSelect';

const LABELS: Record<string, string> = {
  client_name: 'Client',
  project_name: 'Project',
  fielding_category: 'Fielding category',
  country: 'Country',
  gender: 'Gender',
  fielding_type: 'Fielding type',
  cell_type: 'Cell type',
  retailer: 'Retailer',
  category: 'Category',
  trip_mission: 'Trip mission',
  findability: 'Findability',
  organization: 'Organization',
  variety: 'Variety',
  planned_vs_actual: 'Planned vs actual',
  category_barriers: 'Category barriers',
};

const SHOWN = Object.keys(LABELS);

export function useFacets() {
  return useQuery({
    queryKey: ['facets'],
    queryFn: async () =>
      (await api.get<{ facets: Record<string, FacetValue[]> }>('/videos/facets')).data.facets,
    staleTime: 1000 * 60 * 30,
  });
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Live total video count for the current filter spec, shown in big font. */
function LiveCount({ spec }: { spec: FilterSpec }) {
  const debounced = useDebounced(spec, 400);
  const { data, isFetching } = useQuery({
    queryKey: ['count', debounced],
    queryFn: async () =>
      (await api.post<{ total: number | null }>('/videos/count', { filter_spec: debounced })).data.total,
    placeholderData: (prev) => prev,
  });

  return (
    <div
      style={{
        background: 'linear-gradient(135deg, var(--pastel-blue), var(--pastel-lavender))',
        borderRadius: 'var(--radius)',
        padding: '18px 22px',
        marginBottom: 18,
        display: 'flex',
        alignItems: 'baseline',
        gap: 12,
      }}
    >
      <div style={{ fontSize: 40, fontWeight: 800, color: 'var(--lavender-deep)', lineHeight: 1 }}>
        {data === null || data === undefined ? '—' : data.toLocaleString()}
      </div>
      <div className="muted" style={{ fontSize: 13 }}>
        matching videos {isFetching && <span style={{ marginLeft: 6 }}>updating…</span>}
      </div>
    </div>
  );
}

export function FilterPanel({
  value,
  onChange,
  showCount = false,
}: {
  value: FilterSpec;
  onChange: (f: FilterSpec) => void;
  showCount?: boolean;
}) {
  const { data: facets, isLoading } = useFacets();

  const setValues = (col: string, values: string[]) => {
    const filters = { ...value.filters, [col]: values };
    if (values.length === 0) delete filters[col];
    onChange({ ...value, filters });
  };

  const setDate = (k: 'from' | 'to', v: string) =>
    onChange({ ...value, date_range: { ...value.date_range, [k]: v || undefined } });

  return (
    <div className="stack" style={{ gap: 16 }}>
      {showCount && <LiveCount spec={value} />}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
        <div>
          <label className="label">Date from</label>
          <input
            type="date"
            className="input"
            value={value.date_range?.from ?? ''}
            onChange={(e) => setDate('from', e.target.value)}
          />
        </div>
        <div>
          <label className="label">Date to</label>
          <input
            type="date"
            className="input"
            value={value.date_range?.to ?? ''}
            onChange={(e) => setDate('to', e.target.value)}
          />
        </div>
      </div>

      <div>
        <label className="label">Transcription keyword</label>
        <input
          className="input"
          placeholder="e.g. price, hard to find"
          value={value.keyword ?? ''}
          onChange={(e) => onChange({ ...value, keyword: e.target.value || undefined })}
        />
      </div>

      {isLoading && <div className="spinner" />}

      {facets && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 14 }}>
          {SHOWN.filter((c) => facets[c]?.length).map((col) => (
            <MultiSelect
              key={col}
              label={LABELS[col]}
              options={facets[col]}
              selected={value.filters[col] ?? []}
              onChange={(vals) => setValues(col, vals)}
            />
          ))}
        </div>
      )}
    </div>
  );
}
