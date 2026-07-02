import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { api } from '../lib/api';
import type { Chat, Message, Source } from '../lib/types';
import { streamChat, ChatEvent } from '../lib/stream';
import { ResultChart, ResultTable } from '../components/ResultView';
import { FilterSummary } from './ProjectView';

interface Live {
  status?: string;
  sql?: string;
  content: string;
  sources?: Source[];
  done: boolean;
}

export function ChatView() {
  const { chatId } = useParams();
  const cid = Number(chatId);
  const navigate = useNavigate();
  const [question, setQuestion] = useState('');
  const [live, setLive] = useState<Live | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const scrollRef = useRef<HTMLDivElement>(null);

  const { data: chat } = useQuery({
    queryKey: ['chat', cid],
    queryFn: async () => (await api.get<Chat>(`/chats/${cid}`)).data,
  });
  const { data: history } = useQuery({
    queryKey: ['messages', cid],
    queryFn: async () => (await api.get<Message[]>(`/chats/${cid}/messages`)).data,
  });

  useEffect(() => {
    if (history) setMessages(history);
  }, [history]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages, live]);

  const send = async () => {
    const q = question.trim();
    if (!q || live) return;
    setQuestion('');
    setMessages((m) => [
      ...m,
      { id: -1, chat_id: cid, role: 'user', content: q, created_at: new Date().toISOString() },
    ]);
    setLive({ content: '', done: false });

    try {
      await streamChat(cid, q, (e: ChatEvent) => {
        setLive((prev) => {
          const base = prev ?? { content: '', done: false };
          if (e.type === 'status') return { ...base, status: e.text };
          if (e.type === 'sql') return { ...base, sql: e.sql };
          if (e.type === 'sources') return { ...base, sources: e.sources };
          if (e.type === 'token') return { ...base, content: base.content + (e.text ?? '') };
          if (e.type === 'final') return { ...base, content: e.content ?? base.content, done: true };
          return base;
        });
      });
    } catch {
      setLive((prev) => ({ ...(prev ?? { content: '' }), content: 'Something went wrong.', done: true }));
    }

    // Reload persisted messages (includes chart_spec + result_snapshot).
    const fresh = (await api.get<Message[]>(`/chats/${cid}/messages`)).data;
    setMessages(fresh);
    setLive(null);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh' }}>
      <header
        style={{
          padding: '16px 28px',
          borderBottom: '1px solid var(--border)',
          background: 'var(--surface)',
        }}
      >
        <button
          className="btn btn-ghost btn-sm"
          style={{ border: 'none', marginBottom: 6 }}
          onClick={() => chat && navigate(`/projects/${chat.project_id}`)}
        >
          ← Back to project
        </button>
        <h2 style={{ fontSize: 17 }}>{chat?.title}</h2>
        {chat && <FilterSummary spec={chat.filter_spec} />}
      </header>

      <div ref={scrollRef} style={{ flex: 1, overflow: 'auto', padding: '24px 28px' }}>
        <div style={{ maxWidth: 820, margin: '0 auto' }}>
          {messages.length === 0 && !live && (
            <div className="card" style={{ padding: 28, background: 'var(--pastel-green)', border: 'none' }}>
              <h3 style={{ marginBottom: 6 }}>Ask about this data slice</h3>
              <p className="muted" style={{ fontSize: 13 }}>
                Quantitative — “How many videos by retailer?” · “Trend of negative findability by month”.
                <br />
                Qualitative — “What do shoppers say about pricing?” · “Why did they switch brands?”
                Answers are scoped to the locked filters above and cite the source videos.
              </p>
            </div>
          )}

          {messages.map((m, i) => (
            <MessageBubble key={`${m.id}-${i}`} m={m} />
          ))}

          {live && <LiveBubble live={live} />}
        </div>
      </div>

      <div style={{ padding: '16px 28px', borderTop: '1px solid var(--border)', background: 'var(--surface)' }}>
        <div style={{ maxWidth: 820, margin: '0 auto' }} className="row">
          <textarea
            className="textarea"
            rows={1}
            placeholder="Ask about this data slice..."
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            style={{ resize: 'none' }}
          />
          <button className="btn btn-primary" onClick={send} disabled={!question.trim() || !!live}>
            {live ? <span className="spinner" /> : 'Send'}
          </button>
        </div>
      </div>
    </div>
  );
}

function MessageBubble({ m }: { m: Message }) {
  if (m.role === 'user') {
    return (
      <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 16 }}>
        <div
          style={{
            background: 'var(--pastel-lavender)',
            padding: '10px 14px',
            borderRadius: '14px 14px 4px 14px',
            maxWidth: '75%',
          }}
        >
          {m.content}
        </div>
      </div>
    );
  }
  return (
    <div style={{ marginBottom: 22 }}>
      <div className="card" style={{ padding: 18 }}>
        <div style={{ whiteSpace: 'pre-wrap' }}>{m.content}</div>
        {m.error && !m.result_snapshot && (
          <div className="chip chip-peach" style={{ marginTop: 10 }}>
            {m.error}
          </div>
        )}
        {m.chart_spec && m.result_snapshot && (
          <div style={{ marginTop: 16 }}>
            <ResultChart chart={m.chart_spec} snapshot={m.result_snapshot} />
          </div>
        )}
        {m.result_snapshot && (m.result_snapshot.rows?.length ?? 0) > 0 && (
          <div style={{ marginTop: 16 }}>
            <ResultTable snapshot={m.result_snapshot} />
          </div>
        )}
        {m.result_snapshot?.sources && m.result_snapshot.sources.length > 0 && (
          <Sources sources={m.result_snapshot.sources} />
        )}
        {m.generated_sql && <SqlDisclosure sql={m.generated_sql} />}
      </div>
    </div>
  );
}

function LiveBubble({ live }: { live: Live }) {
  return (
    <div style={{ marginBottom: 22 }}>
      <div className="card" style={{ padding: 18 }}>
        {!live.content && live.status && (
          <div className="row faint" style={{ fontSize: 13 }}>
            <span className="spinner" /> {live.status}
          </div>
        )}
        {live.content && <div style={{ whiteSpace: 'pre-wrap' }}>{live.content}</div>}
        {live.sources && live.sources.length > 0 && <Sources sources={live.sources} />}
        {live.sql && <SqlDisclosure sql={live.sql} />}
      </div>
    </div>
  );
}

function Sources({ sources }: { sources: Source[] }) {
  const [open, setOpen] = useState(true);
  return (
    <div style={{ marginTop: 16 }}>
      <button
        className="btn btn-ghost btn-sm"
        style={{ border: 'none', padding: 0, color: 'var(--ink-faint)' }}
        onClick={() => setOpen(!open)}
      >
        {open ? '▾' : '▸'} Sources ({sources.length})
      </button>
      {open && (
        <div className="stack" style={{ gap: 10, marginTop: 10 }}>
          {sources.map((s, i) => (
            <div
              key={`${s.video_id}-${i}`}
              style={{
                padding: 12,
                background: 'var(--bg)',
                border: '1px solid var(--border)',
                borderRadius: 'var(--radius-sm)',
              }}
            >
              <div
                className="row"
                style={{ justifyContent: 'space-between', fontSize: 12, marginBottom: 6 }}
              >
                <span style={{ fontWeight: 600 }}>Video #{s.video_id}</span>
                <span className="faint">
                  {[s.client_name, s.category, s.retailer].filter(Boolean).join(' · ')}
                </span>
              </div>
              <div style={{ fontSize: 13, color: 'var(--ink)' }}>“{s.snippet}”</div>
              {(s.date_added || s.video_path) && (
                <div className="faint" style={{ fontSize: 11, marginTop: 6 }}>
                  {s.date_added?.slice(0, 10)}
                  {s.video_path ? ` · ${s.video_path}` : ''}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function SqlDisclosure({ sql }: { sql: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div style={{ marginTop: 12 }}>
      <button
        className="btn btn-ghost btn-sm"
        style={{ border: 'none', padding: 0, color: 'var(--ink-faint)' }}
        onClick={() => setOpen(!open)}
      >
        {open ? '▾' : '▸'} View SQL
      </button>
      {open && (
        <pre
          style={{
            marginTop: 8,
            padding: 12,
            background: 'var(--bg)',
            borderRadius: 'var(--radius-sm)',
            fontSize: 12,
            overflow: 'auto',
            border: '1px solid var(--border)',
          }}
        >
          {sql}
        </pre>
      )}
    </div>
  );
}
