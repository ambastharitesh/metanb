import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api } from '../lib/api';
import type { Project } from '../lib/types';

type SortKey = 'updated' | 'name' | 'chats' | 'created';
type RoleFilter = 'all' | 'owned' | 'shared';

export function Projects() {
  const qc = useQueryClient();
  const navigate = useNavigate();

  const [tab, setTab] = useState<'active' | 'archived'>('active');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState<SortKey>('updated');
  const [roleFilter, setRoleFilter] = useState<RoleFilter>('all');
  const [activeTags, setActiveTags] = useState<string[]>([]);

  const [creating, setCreating] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [editing, setEditing] = useState<Project | null>(null);

  const { data: projects, isLoading } = useQuery({
    queryKey: ['projects', tab],
    queryFn: async () =>
      (await api.get<Project[]>('/projects', { params: { archived: tab === 'archived' } })).data,
  });

  const invalidate = () => qc.invalidateQueries({ queryKey: ['projects'] });

  const create = useMutation({
    mutationFn: async () => (await api.post<Project>('/projects', { name, description })).data,
    onSuccess: (p) => {
      invalidate();
      setCreating(false);
      setName('');
      setDescription('');
      navigate(`/projects/${p.id}`);
    },
  });

  // All tags present in the current list, for the filter row.
  const allTags = useMemo(() => {
    const s = new Set<string>();
    projects?.forEach((p) => p.tags?.forEach((t) => s.add(t)));
    return Array.from(s).sort();
  }, [projects]);

  const visible = useMemo(() => {
    let list = projects ? [...projects] : [];
    const q = search.trim().toLowerCase();
    if (q) {
      list = list.filter(
        (p) =>
          p.name.toLowerCase().includes(q) ||
          (p.description || '').toLowerCase().includes(q) ||
          p.tags?.some((t) => t.toLowerCase().includes(q))
      );
    }
    if (roleFilter === 'owned') list = list.filter((p) => p.role === 'owner');
    if (roleFilter === 'shared') list = list.filter((p) => p.role !== 'owner');
    if (activeTags.length) list = list.filter((p) => activeTags.some((t) => p.tags?.includes(t)));

    list.sort((a, b) => {
      switch (sort) {
        case 'name':
          return a.name.localeCompare(b.name);
        case 'chats':
          return (b.chat_count || 0) - (a.chat_count || 0);
        case 'created':
          return b.created_at.localeCompare(a.created_at);
        default:
          return b.updated_at.localeCompare(a.updated_at);
      }
    });
    return list;
  }, [projects, search, roleFilter, activeTags, sort]);

  const toggleTag = (t: string) =>
    setActiveTags((cur) => (cur.includes(t) ? cur.filter((x) => x !== t) : [...cur, t]));

  const hasFilters = !!search || roleFilter !== 'all' || activeTags.length > 0;

  return (
    <div style={{ maxWidth: 1100, margin: '0 auto', padding: '36px 32px' }}>
      <div className="row spread" style={{ marginBottom: 20 }}>
        <div>
          <h1 style={{ fontSize: 24 }}>Projects</h1>
          <p className="muted" style={{ marginTop: 4 }}>
            Organize your analyses into projects and chats.
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => setCreating(true)}>
          + New project
        </button>
      </div>

      {/* Toolbar */}
      <div className="proj-toolbar">
        <div className="proj-tabs">
          <button
            className={`proj-tab ${tab === 'active' ? 'is-active' : ''}`}
            onClick={() => setTab('active')}
          >
            Active
          </button>
          <button
            className={`proj-tab ${tab === 'archived' ? 'is-active' : ''}`}
            onClick={() => setTab('archived')}
          >
            Archived
          </button>
        </div>

        <input
          className="input proj-search"
          placeholder="Search projects…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />

        <div className="proj-chip-group">
          {(['all', 'owned', 'shared'] as RoleFilter[]).map((r) => (
            <button
              key={r}
              className={`proj-filter-chip ${roleFilter === r ? 'is-on' : ''}`}
              onClick={() => setRoleFilter(r)}
            >
              {r === 'all' ? 'All' : r === 'owned' ? 'Owned by me' : 'Shared with me'}
            </button>
          ))}
        </div>

        <select
          className="input proj-sort"
          value={sort}
          onChange={(e) => setSort(e.target.value as SortKey)}
        >
          <option value="updated">Recently updated</option>
          <option value="created">Newest</option>
          <option value="name">Name (A–Z)</option>
          <option value="chats">Most chats</option>
        </select>
      </div>

      {allTags.length > 0 && (
        <div className="proj-tagfilter">
          <span className="faint" style={{ fontSize: 12 }}>
            Tags:
          </span>
          {allTags.map((t) => (
            <button
              key={t}
              className={`tag-chip ${activeTags.includes(t) ? 'is-on' : ''}`}
              style={tagStyle(t)}
              onClick={() => toggleTag(t)}
            >
              {t}
            </button>
          ))}
          {activeTags.length > 0 && (
            <button className="btn btn-ghost btn-sm" onClick={() => setActiveTags([])}>
              Clear
            </button>
          )}
        </div>
      )}

      {creating && (
        <div className="card" style={{ padding: 20, margin: '16px 0' }}>
          <div className="stack" style={{ gap: 12 }}>
            <div>
              <label className="label">Name</label>
              <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
            </div>
            <div>
              <label className="label">Description (optional)</label>
              <input
                className="input"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>
            <div className="row">
              <button
                className="btn btn-primary"
                disabled={!name || create.isPending}
                onClick={() => create.mutate()}
              >
                Create
              </button>
              <button className="btn btn-ghost" onClick={() => setCreating(false)}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {isLoading && <div className="spinner" style={{ marginTop: 24 }} />}

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
          gap: 16,
          marginTop: 16,
        }}
      >
        {visible.map((p, i) => (
          <ProjectCard
            key={p.id}
            project={p}
            accent={cardAccent(i)}
            archivedView={tab === 'archived'}
            onOpen={() => navigate(`/projects/${p.id}`)}
            onEdit={() => setEditing(p)}
            onChanged={invalidate}
            onFilterTag={toggleTag}
          />
        ))}
      </div>

      {!isLoading && visible.length === 0 && (
        <div className="card" style={{ padding: 40, textAlign: 'center', marginTop: 16 }}>
          <p className="muted">
            {tab === 'archived'
              ? 'No archived projects.'
              : hasFilters
              ? 'No projects match your filters.'
              : 'No projects yet. Create one to get started.'}
          </p>
        </div>
      )}

      {editing && (
        <EditProjectModal
          project={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            invalidate();
            setEditing(null);
          }}
        />
      )}
    </div>
  );
}

function ProjectCard({
  project: p,
  accent: a,
  archivedView,
  onOpen,
  onEdit,
  onChanged,
  onFilterTag,
}: {
  project: Project;
  accent: { tint: string; deep: string };
  archivedView: boolean;
  onOpen: () => void;
  onEdit: () => void;
  onChanged: () => void;
  onFilterTag: (t: string) => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [addingTag, setAddingTag] = useState(false);
  const [tagInput, setTagInput] = useState('');
  const menuRef = useRef<HTMLDivElement>(null);
  const isOwner = p.role === 'owner';

  useEffect(() => {
    if (!menuOpen) return;
    const onDoc = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, [menuOpen]);

  const archive = useMutation({
    mutationFn: async () => api.delete(`/projects/${p.id}`),
    onSuccess: onChanged,
  });
  const restore = useMutation({
    mutationFn: async () => api.post(`/projects/${p.id}/restore`),
    onSuccess: onChanged,
  });
  const addTag = useMutation({
    mutationFn: async (label: string) => api.post(`/projects/${p.id}/tags`, { label }),
    onSuccess: () => {
      setTagInput('');
      setAddingTag(false);
      onChanged();
    },
  });
  const removeTag = useMutation({
    mutationFn: async (label: string) =>
      api.delete(`/projects/${p.id}/tags/${encodeURIComponent(label)}`),
    onSuccess: onChanged,
  });

  const stop = (e: React.MouseEvent) => e.stopPropagation();

  return (
    <div
      className="card project-card"
      onClick={onOpen}
      style={
        {
          padding: 20,
          cursor: 'pointer',
          borderTop: `3px solid ${a.deep}`,
          opacity: archivedView ? 0.85 : 1,
          ['--pc-tint' as string]: a.tint,
          ['--pc-deep' as string]: a.deep,
        } as React.CSSProperties
      }
    >
      <div className="row spread" style={{ alignItems: 'flex-start' }}>
        <h3 style={{ fontSize: 16, paddingRight: 8 }}>{p.name}</h3>
        <div className="row" style={{ gap: 6, alignItems: 'center' }}>
          <span className={`chip chip-${roleColor(p.role)}`}>{p.role}</span>
          <div ref={menuRef} style={{ position: 'relative' }} onClick={stop}>
            <button
              className="proj-menu-btn"
              aria-label="Project actions"
              onClick={() => setMenuOpen((v) => !v)}
            >
              ⋯
            </button>
            {menuOpen && (
              <div className="proj-menu">
                {archivedView ? (
                  <button
                    className="proj-menu-item"
                    disabled={!isOwner || restore.isPending}
                    onClick={() => {
                      setMenuOpen(false);
                      restore.mutate();
                    }}
                  >
                    Restore
                  </button>
                ) : (
                  <>
                    <button
                      className="proj-menu-item"
                      onClick={() => {
                        setMenuOpen(false);
                        onEdit();
                      }}
                    >
                      Rename / edit
                    </button>
                    <button
                      className="proj-menu-item"
                      onClick={() => {
                        setMenuOpen(false);
                        setAddingTag(true);
                      }}
                    >
                      Add tag
                    </button>
                    <button
                      className="proj-menu-item danger"
                      disabled={!isOwner || archive.isPending}
                      onClick={() => {
                        setMenuOpen(false);
                        archive.mutate();
                      }}
                      title={isOwner ? '' : 'Only the owner can archive'}
                    >
                      Archive
                    </button>
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      <p className="muted" style={{ minHeight: 20, marginTop: 6, fontSize: 13 }}>
        {p.description || 'No description'}
      </p>

      {(p.tags?.length > 0 || addingTag) && (
        <div className="proj-card-tags" onClick={stop}>
          {p.tags?.map((t) => (
            <span key={t} className="tag-chip" style={tagStyle(t)}>
              <button className="tag-chip-label" onClick={() => onFilterTag(t)} title="Filter by tag">
                {t}
              </button>
              {!archivedView && (
                <button
                  className="tag-chip-x"
                  onClick={() => removeTag.mutate(t)}
                  aria-label={`Remove tag ${t}`}
                >
                  ×
                </button>
              )}
            </span>
          ))}
          {addingTag && (
            <input
              className="input tag-input"
              autoFocus
              placeholder="tag…"
              value={tagInput}
              onChange={(e) => setTagInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && tagInput.trim()) addTag.mutate(tagInput.trim());
                if (e.key === 'Escape') {
                  setAddingTag(false);
                  setTagInput('');
                }
              }}
              onBlur={() => {
                if (tagInput.trim()) addTag.mutate(tagInput.trim());
                else setAddingTag(false);
              }}
            />
          )}
        </div>
      )}

      <div className="row spread" style={{ marginTop: 12, alignItems: 'center' }}>
        <span className="faint" style={{ fontSize: 12 }}>
          {p.chat_count} {p.chat_count === 1 ? 'chat' : 'chats'}
        </span>
        {!archivedView && !addingTag && (p.tags?.length ?? 0) === 0 && (
          <button
            className="proj-addtag-link"
            onClick={(e) => {
              stop(e);
              setAddingTag(true);
            }}
          >
            + tag
          </button>
        )}
      </div>
    </div>
  );
}

function EditProjectModal({
  project,
  onClose,
  onSaved,
}: {
  project: Project;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description || '');

  const save = useMutation({
    mutationFn: async () => api.patch(`/projects/${project.id}`, { name, description }),
    onSuccess: onSaved,
  });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div className="modal-overlay" onMouseDown={onClose}>
      <div className="modal-card" onMouseDown={(e) => e.stopPropagation()} style={{ maxWidth: 460 }}>
        <h3 style={{ fontSize: 18, marginBottom: 16 }}>Edit project</h3>
        <div className="stack" style={{ gap: 12 }}>
          <div>
            <label className="label">Name</label>
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
          </div>
          <div>
            <label className="label">Description</label>
            <input
              className="input"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          <div className="row" style={{ justifyContent: 'flex-end', gap: 8 }}>
            <button className="btn btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button
              className="btn btn-primary"
              disabled={!name || save.isPending}
              onClick={() => save.mutate()}
            >
              Save
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

/** Brand-palette tint/deep pairs cycled across the project cards. */
function cardAccent(i: number) {
  const c = [
    { tint: '#e6f0fb', deep: '#046bd2' }, // blue
    { tint: '#ddf1f2', deep: '#2a9aa2' }, // teal
    { tint: '#fbf4d6', deep: '#cba32f' }, // gold
    { tint: '#e9ebf7', deep: '#3a4aa0' }, // periwinkle
  ];
  return c[i % c.length];
}

function roleColor(role: string) {
  return role === 'owner' ? 'lavender' : role === 'editor' ? 'blue' : 'green';
}

// Stable per-label color so the same tag looks identical across every card.
const TAG_PALETTE = [
  { bg: '#e6f0fb', fg: '#0a5bb0' },
  { bg: '#ddf1f2', fg: '#1f7c83' },
  { bg: '#fbf4d6', fg: '#8a6d16' },
  { bg: '#e9ebf7', fg: '#3a4aa0' },
  { bg: '#fce7ef', fg: '#b0396b' },
  { bg: '#e5f4e8', fg: '#2f7d4a' },
  { bg: '#f0e9fb', fg: '#6b3fb0' },
];

function tagStyle(label: string): React.CSSProperties {
  let h = 0;
  for (let i = 0; i < label.length; i++) h = (h * 31 + label.charCodeAt(i)) >>> 0;
  const c = TAG_PALETTE[h % TAG_PALETTE.length];
  return { background: c.bg, color: c.fg };
}
