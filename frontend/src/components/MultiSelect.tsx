import { useEffect, useRef, useState } from 'react';
import type { FacetValue } from '../lib/types';

export function MultiSelect({
  label,
  options,
  selected,
  onChange,
}: {
  label: string;
  options: FacetValue[];
  selected: string[];
  onChange: (values: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, [open]);

  const toggle = (v: string) => {
    onChange(selected.includes(v) ? selected.filter((x) => x !== v) : [...selected, v]);
  };

  const filtered = search
    ? options.filter((o) => String(o.value).toLowerCase().includes(search.toLowerCase()))
    : options;

  const summary =
    selected.length === 0
      ? 'Any'
      : selected.length <= 2
      ? selected.join(', ')
      : `${selected.length} selected`;

  return (
    <div ref={ref} style={{ position: 'relative' }}>
      <label className="label">
        {label}
        {selected.length > 0 && <span style={{ color: 'var(--primary)' }}> · {selected.length}</span>}
      </label>
      <button
        type="button"
        className="select"
        onClick={() => setOpen((o) => !o)}
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          textAlign: 'left',
          cursor: 'pointer',
          color: selected.length ? 'var(--ink)' : 'var(--ink-faint)',
        }}
      >
        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {summary}
        </span>
        <span className="faint" style={{ marginLeft: 8 }}>{open ? '▴' : '▾'}</span>
      </button>

      {open && (
        <div
          style={{
            position: 'absolute',
            zIndex: 20,
            top: 'calc(100% + 4px)',
            left: 0,
            // Wider than the (often narrow) trigger cell so option text isn't cut off.
            minWidth: 260,
            maxWidth: 360,
            width: 'max-content',
            background: 'var(--surface)',
            border: '1px solid var(--border-strong)',
            borderRadius: 'var(--radius-sm)',
            boxShadow: 'var(--shadow-md)',
            padding: 8,
          }}
        >
          <div className="row spread" style={{ marginBottom: 6 }}>
            <input
              className="input"
              autoFocus
              placeholder="Search..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ padding: '6px 9px', fontSize: 13 }}
            />
            {selected.length > 0 && (
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                style={{ border: 'none', whiteSpace: 'nowrap' }}
                onClick={() => onChange([])}
              >
                Clear
              </button>
            )}
          </div>
          <div style={{ maxHeight: 220, overflow: 'auto' }}>
            {filtered.length === 0 && <div className="faint" style={{ padding: 8, fontSize: 13 }}>No matches</div>}
            {filtered.map((o) => {
              const v = String(o.value);
              const on = selected.includes(v);
              return (
                <label
                  key={v}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 8,
                    padding: '5px 8px',
                    borderRadius: 6,
                    cursor: 'pointer',
                    background: on ? 'var(--primary-soft)' : 'transparent',
                    fontSize: 12,
                  }}
                >
                  <input type="checkbox" checked={on} onChange={() => toggle(v)} style={{ flexShrink: 0 }} />
                  <span style={{ flex: 1, overflowWrap: 'anywhere' }}>{v}</span>
                  <span className="faint" style={{ fontSize: 10.5, flexShrink: 0 }}>
                    {o.count.toLocaleString()}
                  </span>
                </label>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
