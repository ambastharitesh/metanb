import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api } from '../lib/api';
import type { Project } from '../lib/types';

export function Projects() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');

  const { data: projects, isLoading } = useQuery({
    queryKey: ['projects'],
    queryFn: async () => (await api.get<Project[]>('/projects')).data,
  });

  const create = useMutation({
    mutationFn: async () => (await api.post<Project>('/projects', { name, description })).data,
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ['projects'] });
      setCreating(false);
      setName('');
      setDescription('');
      navigate(`/projects/${p.id}`);
    },
  });

  return (
    <div style={{ maxWidth: 1000, margin: '0 auto', padding: '36px 32px' }}>
      <div className="row spread" style={{ marginBottom: 24 }}>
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

      {creating && (
        <div className="card" style={{ padding: 20, marginBottom: 20 }}>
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
              <button className="btn btn-primary" disabled={!name || create.isPending} onClick={() => create.mutate()}>
                Create
              </button>
              <button className="btn btn-ghost" onClick={() => setCreating(false)}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {isLoading && <div className="spinner" />}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 16 }}>
        {projects?.map((p, i) => (
          <div
            key={p.id}
            className="card"
            onClick={() => navigate(`/projects/${p.id}`)}
            style={{ padding: 20, cursor: 'pointer', borderTop: `3px solid ${cardAccent(i)}` }}
          >
            <div className="row spread">
              <h3 style={{ fontSize: 16 }}>{p.name}</h3>
              <span className={`chip chip-${roleColor(p.role)}`}>{p.role}</span>
            </div>
            <p className="muted" style={{ minHeight: 20, marginTop: 6, fontSize: 13 }}>
              {p.description || 'No description'}
            </p>
            <div className="faint" style={{ fontSize: 12, marginTop: 12 }}>
              {p.chat_count} {p.chat_count === 1 ? 'chat' : 'chats'}
            </div>
          </div>
        ))}
      </div>

      {projects?.length === 0 && !creating && (
        <div className="card" style={{ padding: 40, textAlign: 'center' }}>
          <p className="muted">No projects yet. Create one to get started.</p>
        </div>
      )}
    </div>
  );
}

function cardAccent(i: number) {
  const c = ['var(--lavender-deep)', 'var(--blue-deep)', 'var(--green-deep)', 'var(--peach-deep)', 'var(--rose-deep)'];
  return c[i % c.length];
}
function roleColor(role: string) {
  return role === 'owner' ? 'lavender' : role === 'editor' ? 'blue' : 'green';
}
