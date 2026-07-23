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

// Part 1 — tucked away under a collapsed "Extra Filters" section (keyword lives here too).
const EXTRA_COLS = [
  'client_name',
  'project_name',
  'fielding_category',
  'gender',
  'fielding_type',
  'cell_type',
];

// Part 2 — the primary filters, always visible.
const MAIN_COLS = [
  'country',
  'retailer',
  'category',
  'trip_mission',
  'findability',
  'organization',
  'variety',
  'planned_vs_actual',
  'category_barriers',
];

/** Per-column display ordering tweaks (backend returns values by count desc). */
function orderOptions(col: string, opts: FacetValue[]): FacetValue[] {
  if (col === 'country') {
    // USA / United States pinned to the top.
    const isUsa = (v: string) =>
      /^(usa|u\.?\s?s\.?\s?a\.?|united\s+states(\s+of\s+america)?|u\.?\s?s\.?)$/i.test(v.trim());
    const front = opts.filter((o) => isUsa(String(o.value)));
    const rest = opts.filter((o) => !isUsa(String(o.value)));
    return front.length ? [...front, ...rest] : opts;
  }
  if (col === 'category') {
    // The catch-all "Multi-Category" pushed to the bottom.
    const isMulti = (v: string) => /^multi-category$/i.test(v.trim());
    const multi = opts.filter((o) => isMulti(String(o.value)));
    const rest = opts.filter((o) => !isMulti(String(o.value)));
    return multi.length ? [...rest, ...multi] : opts;
  }
  return opts;
}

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

// Rotating reassurance while the (cold) facet index is built the first time.
const LOADING_MESSAGES = [
  'Setting up your filters…',
  'Queuing up the videos…',
  'Counting a million shopper moments…',
  'Organizing clients & categories…',
  'Indexing retailers & countries…',
  'Sorting fielding types & cells…',
  'Almost there — putting it all together…',
];

/** Friendly loader with cycling status messages for the long first facet load. */
function FilterLoading() {
  const [i, setI] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setI((n) => (n + 1) % LOADING_MESSAGES.length), 2200);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="filter-loading" role="status" aria-live="polite">
      <span className="spinner" />
      <div className="stack" style={{ gap: 3 }}>
        <span key={i} className="filter-loading-msg">{LOADING_MESSAGES[i]}</span>
        <span className="filter-loading-sub">
          Preparing every filter for the full library — the first load can take up to a minute.
          Hang tight, this is a one-time warm-up.
        </span>
      </div>
    </div>
  );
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
  const [extraOpen, setExtraOpen] = useState(false);

  const setValues = (col: string, values: string[]) => {
    const filters = { ...value.filters, [col]: values };
    if (values.length === 0) delete filters[col];
    onChange({ ...value, filters });
  };

  const setDate = (k: 'from' | 'to', v: string) =>
    onChange({ ...value, date_range: { ...value.date_range, [k]: v || undefined } });

  const gridStyle = {
    display: 'grid',
    gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))',
    gap: 14,
  } as const;

  const renderSelects = (cols: string[]) =>
    facets &&
    cols
      .filter((c) => facets[c]?.length)
      .map((col) => (
        <MultiSelect
          key={col}
          label={LABELS[col]}
          options={orderOptions(col, facets[col])}
          selected={value.filters[col] ?? []}
          onChange={(vals) => setValues(col, vals)}
        />
      ));

  // Count of active filters hidden inside the collapsed "Extra Filters" section.
  const activeExtra =
    (value.keyword ? 1 : 0) +
    EXTRA_COLS.filter((c) => (value.filters[c]?.length ?? 0) > 0).length;

  return (
    <div className="stack" style={{ gap: 16 }}>
      {showCount && <LiveCount spec={value} />}

      {/* Part 1 — Extra Filters, collapsed by default. */}
      <div className="filter-section">
        <button
          type="button"
          className="filter-section-head"
          onClick={() => setExtraOpen((o) => !o)}
          aria-expanded={extraOpen}
        >
          <span className="row" style={{ gap: 8 }}>
            <span className="chevron">{extraOpen ? '▾' : '▸'}</span>
            Extra Filters
          </span>
          {activeExtra > 0 && <span className="filter-badge">{activeExtra} active</span>}
        </button>

        {extraOpen && (
          <div className="stack" style={{ gap: 16, marginTop: 14 }}>
            <div>
              <label className="label">Transcription keyword</label>
              <input
                className="input"
                placeholder="e.g. price, hard to find"
                value={value.keyword ?? ''}
                onChange={(e) => onChange({ ...value, keyword: e.target.value || undefined })}
              />
            </div>
            {isLoading && <FilterLoading />}
            {facets && <div style={gridStyle}>{renderSelects(EXTRA_COLS)}</div>}
          </div>
        )}
      </div>

      {/* Part 2 — primary filters, always visible. */}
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

      {isLoading && <FilterLoading />}
      {facets && <div style={gridStyle}>{renderSelects(MAIN_COLS)}</div>}
    </div>
  );
}
