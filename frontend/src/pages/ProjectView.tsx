import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { api } from '../lib/api';
import type { Chat, FilterSpec, Member, Project, Role } from '../lib/types';
import { FilterPanel } from '../components/FilterPanel';

export function ProjectView() {
  const { projectId } = useParams();
  const pid = Number(projectId);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [tab, setTab] = useState<'chats' | 'members'>('chats');
  const [newChat, setNewChat] = useState(false);

  const { data: project } = useQuery({
    queryKey: ['projects'],
    queryFn: async () => (await api.get<Project[]>('/projects')).data,
    select: (rows) => rows.find((p) => p.id === pid),
  });
  const { data: chats } = useQuery({
    queryKey: ['chats', pid],
    queryFn: async () => (await api.get<Chat[]>(`/projects/${pid}/chats`)).data,
  });

  const canEdit = project?.role === 'owner' || project?.role === 'editor';

  return (
    <div style={{ maxWidth: 1000, margin: '0 auto', padding: '36px 32px' }}>
      <button className="btn btn-ghost btn-sm" onClick={() => navigate('/')} style={{ border: 'none', marginBottom: 12 }}>
        ← Projects
      </button>
      <div className="row spread" style={{ marginBottom: 4 }}>
        <h1 style={{ fontSize: 24 }}>{project?.name ?? '...'}</h1>
        {canEdit && tab === 'chats' && (
          <button className="btn btn-primary" onClick={() => setNewChat(true)}>
            + New chat
          </button>
        )}
      </div>
      <p className="muted">{project?.description}</p>

      <div className="row" style={{ gap: 4, margin: '20px 0', borderBottom: '1px solid var(--border)' }}>
        <Tab active={tab === 'chats'} onClick={() => setTab('chats')}>
          Chats
        </Tab>
        <Tab active={tab === 'members'} onClick={() => setTab('members')}>
          Members
        </Tab>
      </div>

      {newChat && (
        <NewChatDialog pid={pid} onClose={() => setNewChat(false)} />
      )}

      {tab === 'chats' && (
        <div className="stack" style={{ gap: 10 }}>
          {chats?.map((c) => (
            <div
              key={c.id}
              className="card"
              onClick={() => navigate(`/chats/${c.id}`)}
              style={{ padding: 16, cursor: 'pointer' }}
            >
              <div className="row spread">
                <h3 style={{ fontSize: 15 }}>{c.title}</h3>
                <span className="faint" style={{ fontSize: 12 }}>
                  {new Date(c.updated_at).toLocaleDateString()}
                </span>
              </div>
              <FilterSummary spec={c.filter_spec} />
            </div>
          ))}
          {chats?.length === 0 && <p className="muted">No chats yet.</p>}
        </div>
      )}

      {tab === 'members' && <Members pid={pid} canManage={project?.role === 'owner'} />}
    </div>
  );

  function NewChatDialog({ pid, onClose }: { pid: number; onClose: () => void }) {
    const [title, setTitle] = useState('');
    const [spec, setSpec] = useState<FilterSpec>({ filters: {} });

    const create = useMutation({
      mutationFn: async () =>
        (await api.post<Chat>(`/projects/${pid}/chats`, { title: title || 'New chat', filter_spec: spec })).data,
      onSuccess: (c) => {
        qc.invalidateQueries({ queryKey: ['chats', pid] });
        navigate(`/chats/${c.id}`);
      },
    });

    return (
      <div className="card" style={{ padding: 22, marginBottom: 20 }}>
        <h3 style={{ marginBottom: 4 }}>New chat</h3>
        <p className="muted" style={{ fontSize: 13, marginBottom: 16 }}>
          Pick the data scope for this chat. These filters are locked for the whole conversation.
        </p>
        <div style={{ marginBottom: 16 }}>
          <label className="label">Chat title</label>
          <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Ornua dairy findability" />
        </div>
        <FilterPanel value={spec} onChange={setSpec} showCount />
        <div className="row" style={{ marginTop: 18 }}>
          <button className="btn btn-primary" disabled={create.isPending} onClick={() => create.mutate()}>
            Start chat
          </button>
          <button className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
        </div>
      </div>
    );
  }
}

function Tab({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className="btn btn-ghost btn-sm"
      style={{
        border: 'none',
        borderBottom: active ? '2px solid var(--primary)' : '2px solid transparent',
        borderRadius: 0,
        color: active ? 'var(--primary)' : 'var(--ink-soft)',
        fontWeight: active ? 600 : 500,
      }}
    >
      {children}
    </button>
  );
}

export function FilterSummary({ spec }: { spec: FilterSpec }) {
  const chips: string[] = [];
  if (spec.date_range?.from || spec.date_range?.to)
    chips.push(`${spec.date_range?.from ?? '…'} → ${spec.date_range?.to ?? '…'}`);
  Object.entries(spec.filters ?? {}).forEach(([k, v]) => chips.push(`${k}: ${v.join(', ')}`));
  if (spec.keyword) chips.push(`“${spec.keyword}”`);
  if (!chips.length) return <span className="faint" style={{ fontSize: 12 }}>All data (no filters)</span>;
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
      {chips.map((c, i) => (
        <span key={i} className="chip chip-blue" style={{ fontSize: 11.5 }}>
          {c}
        </span>
      ))}
    </div>
  );
}

function Members({ pid, canManage }: { pid: number; canManage?: boolean }) {
  const qc = useQueryClient();
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('viewer');

  const { data: members } = useQuery({
    queryKey: ['members', pid],
    queryFn: async () => (await api.get<Member[]>(`/projects/${pid}/members`)).data,
  });
  const add = useMutation({
    mutationFn: async () => (await api.post(`/projects/${pid}/members`, { email, role })).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['members', pid] });
      setEmail('');
    },
  });
  const remove = useMutation({
    mutationFn: async (uid: number) => api.delete(`/projects/${pid}/members/${uid}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['members', pid] }),
  });

  return (
    <div className="stack" style={{ gap: 14 }}>
      {canManage && (
        <div className="card" style={{ padding: 16 }}>
          <div className="row" style={{ alignItems: 'flex-end' }}>
            <div style={{ flex: 1 }}>
              <label className="label">Invite by email</label>
              <input className="input" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="teammate@company.com" />
            </div>
            <select className="select" style={{ width: 120 }} value={role} onChange={(e) => setRole(e.target.value as Role)}>
              <option value="viewer">Viewer</option>
              <option value="editor">Editor</option>
              <option value="owner">Owner</option>
            </select>
            <button className="btn btn-primary" disabled={!email || add.isPending} onClick={() => add.mutate()}>
              Add
            </button>
          </div>
        </div>
      )}
      {members?.map((m) => (
        <div key={m.user_id} className="card" style={{ padding: 14 }}>
          <div className="row spread">
            <div>
              <div style={{ fontWeight: 600 }}>{m.name}</div>
              <div className="faint" style={{ fontSize: 12 }}>{m.email}</div>
            </div>
            <div className="row">
              <span className="chip chip-lavender">{m.role}</span>
              {canManage && m.role !== 'owner' && (
                <button className="btn btn-ghost btn-sm" onClick={() => remove.mutate(m.user_id)}>
                  Remove
                </button>
              )}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
