import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { api } from '../lib/api';
import type { Chat, FilterSpec, Message, MessageKind, Source, Verdict } from '../lib/types';
import { streamChat, streamChallenge, ChatEvent, RetrievalMode } from '../lib/stream';
import { ResultChart, ResultTable } from '../components/ResultView';
import {
  VideoViewerProvider,
  useVideoViewer,
  ViewVideoButton,
  PlayIcon,
} from '../components/VideoViewer';
import { FilterSummary } from './ProjectView';

// Inline video citations in answers look like [1026887]; we turn them into
// clickable "view" links when the referenced video is actually playable.
const VIDEO_CITE = '\\[(\\d{3,})\\]';

/** Renders assistant answers as rich, styled markdown (tables, headings, lists…). */
function Markdown({ children }: { children: string }) {
  const { request } = useVideoViewer();

  useEffect(() => {
    const ids: number[] = [];
    const re = new RegExp(VIDEO_CITE, 'g');
    let m: RegExpExecArray | null;
    while ((m = re.exec(children)) !== null) ids.push(Number(m[1]));
    if (ids.length) request(ids);
  }, [children, request]);

  // Rewrite [12345] -> a videoref link so react-markdown gives us a hook to render.
  const processed = children.replace(new RegExp(VIDEO_CITE, 'g'), (_f, id) => `[${id}](videoref:${id})`);

  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{ a: MdAnchor }}
        urlTransform={markdownUrlTransform}
      >
        {processed}
      </ReactMarkdown>
    </div>
  );
}

// Preserve our internal videoref: links (react-markdown's default transform strips
// unknown schemes, which would turn citations into plain new-tab links). Everything
// else still goes through the built-in URL sanitizer.
function markdownUrlTransform(url: string): string {
  return url.startsWith('videoref:') ? url : defaultUrlTransform(url);
}

/** Custom <a>: intercepts videoref: links, leaves normal links alone. */
function MdAnchor({ node, href, children, ...rest }: any) {
  if (typeof href === 'string' && href.startsWith('videoref:')) {
    return <VideoCitation id={Number(href.slice('videoref:'.length))} label={children} />;
  }
  return (
    <a href={href} target="_blank" rel="noreferrer" {...rest}>
      {children}
    </a>
  );
}

/** A cited video id: a play chip when available, otherwise the plain [id] text. */
function VideoCitation({ id, label }: { id: number; label: React.ReactNode }) {
  const { map, open } = useVideoViewer();
  if (map[id]?.available) {
    return (
      <button type="button" className="video-cite" onClick={() => open(id)} title={`Play video #${id}`}>
        <PlayIcon />
        {label}
      </button>
    );
  }
  return <span className="video-cite-plain">[{label}]</span>;
}

/** Highlighted count of videos in the chat's locked scope, shown in the header. */
function ScopeCount({ spec }: { spec: FilterSpec }) {
  const { data } = useQuery({
    queryKey: ['scope-count', spec],
    queryFn: async () =>
      (await api.post<{ total: number | null }>('/videos/count', { filter_spec: spec })).data.total,
    staleTime: 1000 * 60 * 5,
  });
  return (
    <div className="scope-stat" title="Videos matching this chat's locked filters">
      <span className="num">{data === null || data === undefined ? '—' : data.toLocaleString()}</span>
      <span className="lbl">videos in scope</span>
    </div>
  );
}

interface Live {
  status?: string;
  sql?: string;
  content: string;
  sources?: Source[];
  suggestions?: string[];
  done: boolean;
  // Set while a Challenge & Defend rebuttal streams.
  stance?: 'defend' | 'concede';
  rationale?: string;
}

/** A user's dispute in progress: which reasons + note before it's submitted. */
interface ChallengeDraft {
  messageId: number;
  verdict: 'reservation' | 'disagree';
  reasons: string[];
  note: string;
}

/** Everything MessageBubble needs to render the approval bar + dispute flow. */
interface DisputeApi {
  verdictFor: (m: Message) => Verdict | undefined;
  approve: (messageId: number) => void;
  draft: ChallengeDraft | null;
  openDraft: (messageId: number, verdict: 'reservation' | 'disagree') => void;
  setDraft: (d: ChallengeDraft | null) => void;
  submit: () => void;
  busy: boolean;
}

/** Sensible first questions when a fresh chat has no messages yet. */
const STARTER_PROMPTS = [
  'How many videos are in this scope?',
  'Break down the videos by retailer',
  'Show the monthly trend of videos',
  'What do shoppers say about pricing?',
];

export function ChatView() {
  const { chatId } = useParams();
  const cid = Number(chatId);
  const navigate = useNavigate();
  const [question, setQuestion] = useState('');
  const [mode, setMode] = useState<RetrievalMode>('medium');
  const [fontScale, setFontScale] = useState<number>(readStoredScale);
  const [live, setLive] = useState<Live | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  // Verdicts recorded this session (instant UI; server value is source of truth on reload).
  const [localVerdicts, setLocalVerdicts] = useState<Record<number, Verdict>>({});
  const [challengeDraft, setChallengeDraft] = useState<ChallengeDraft | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Apply the reading scale globally (and remember it) so it persists across chats.
  useEffect(() => {
    document.documentElement.style.setProperty('--reader-scale', String(fontScale));
    try {
      localStorage.setItem(FONT_SCALE_KEY, String(fontScale));
    } catch {
      /* ignore storage errors (private mode, etc.) */
    }
  }, [fontScale]);

  const { data: chat } = useQuery({
    queryKey: ['chat', cid],
    queryFn: async () => (await api.get<Chat>(`/chats/${cid}`)).data,
  });
  const { data: history } = useQuery({
    queryKey: ['messages', cid],
    queryFn: async () => (await api.get<Message[]>(`/chats/${cid}/messages`)).data,
  });

  const liveRef = useRef<Live | null>(null);
  liveRef.current = live;

  useEffect(() => {
    // Don't let a background refetch overwrite optimistic/streaming state.
    if (history && !liveRef.current) setMessages(history);
  }, [history]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages, live]);

  const send = async (text?: string) => {
    const q = (text ?? question).trim();
    if (!q || live) return;
    if (text === undefined) setQuestion(''); // keep any draft when a chip is clicked
    setMessages((m) => [
      ...m,
      { id: -1, chat_id: cid, role: 'user', content: q, created_at: new Date().toISOString() },
    ]);
    setLive({ content: '', done: false });

    // Track the streamed text so a completed answer is never lost, even if the
    // reload below hasn't caught the server's persisted copy yet.
    let streamed = '';
    let failed = false;
    try {
      await streamChat(cid, q, (e: ChatEvent) => {
        if (e.type === 'token') streamed += e.text ?? '';
        if (e.type === 'final') streamed = e.content ?? streamed;
        setLive((prev) => {
          const base = prev ?? { content: '', done: false };
          if (e.type === 'status') return { ...base, status: e.text };
          if (e.type === 'sql') return { ...base, sql: e.sql };
          if (e.type === 'sources') return { ...base, sources: e.sources };
          if (e.type === 'suggestions') return { ...base, suggestions: e.suggestions };
          if (e.type === 'token') return { ...base, content: base.content + (e.text ?? '') };
          if (e.type === 'final') return { ...base, content: e.content ?? base.content, done: true };
          return base;
        });
      }, mode);
    } catch {
      failed = true;
      setLive((prev) => ({ ...(prev ?? { content: '' }), content: 'Something went wrong.', done: true }));
    }

    await reloadAfterStream(streamed, failed, 'answer');
  };

  /** Reload persisted messages after a stream; keep the streamed text if the
   *  server copy isn't there yet so a completed answer can never vanish. */
  const reloadAfterStream = async (streamed: string, failed: boolean, fallbackKind: MessageKind) => {
    const fallbackMsg = (): Message => ({
      id: -2,
      chat_id: cid,
      role: 'assistant',
      content: streamed || 'Something went wrong.',
      kind: fallbackKind,
      created_at: new Date().toISOString(),
    });
    try {
      const fresh = (await api.get<Message[]>(`/chats/${cid}/messages`)).data;
      const last = fresh[fresh.length - 1];
      if (last?.role === 'assistant') setMessages(fresh);
      else if (streamed.trim() || failed) setMessages([...fresh, fallbackMsg()]);
      else setMessages(fresh);
    } catch {
      if (streamed.trim() || failed) setMessages((m) => [...m, fallbackMsg()]);
    } finally {
      setLive(null);
    }
  };

  /** Record a "looks right" approval (no rebuttal). */
  const approve = async (messageId: number) => {
    setLocalVerdicts((v) => ({ ...v, [messageId]: 'approved' }));
    setChallengeDraft((d) => (d?.messageId === messageId ? null : d));
    try {
      await api.post(`/chats/${cid}/messages/${messageId}/feedback`, { verdict: 'approved' });
    } catch {
      /* best-effort; the local pill still reflects the click */
    }
  };

  /** Submit a dispute and stream back a defense or a corrected answer. */
  const challenge = async (d: ChallengeDraft) => {
    if (live) return;
    setChallengeDraft(null);
    setLocalVerdicts((v) => ({ ...v, [d.messageId]: d.verdict }));

    const critiqueText =
      [d.reasons.join(', '), d.note.trim()].filter(Boolean).join(' — ') ||
      (d.verdict === 'reservation' ? 'I have a reservation about this.' : 'I disagree with this.');
    setMessages((m) => [
      ...m,
      {
        id: -3,
        chat_id: cid,
        role: 'user',
        kind: 'critique',
        content: critiqueText,
        created_at: new Date().toISOString(),
      },
    ]);
    setLive({ content: '', done: false });

    let streamed = '';
    let failed = false;
    // A holder (not a plain `let`) so its type isn't narrowed away by the closure writes.
    const stanceRef: { current: 'defend' | 'concede' } = { current: 'defend' };
    try {
      await streamChallenge(
        cid,
        d.messageId,
        { verdict: d.verdict, reasons: d.reasons, note: d.note || undefined, mode },
        (e: ChatEvent) => {
          if (e.type === 'token') streamed += e.text ?? '';
          if (e.type === 'final') streamed = e.content ?? streamed;
          if (e.type === 'stance' && e.stance) stanceRef.current = e.stance;
          setLive((prev) => {
            const base = prev ?? { content: '', done: false };
            if (e.type === 'status') return { ...base, status: e.text };
            if (e.type === 'stance') return { ...base, stance: e.stance, rationale: e.rationale };
            if (e.type === 'sql') return { ...base, sql: e.sql };
            if (e.type === 'sources') return { ...base, sources: e.sources };
            if (e.type === 'token') return { ...base, content: base.content + (e.text ?? '') };
            if (e.type === 'final') return { ...base, content: e.content ?? base.content, done: true };
            return base;
          });
        }
      );
    } catch {
      failed = true;
      setLive((prev) => ({ ...(prev ?? { content: '' }), content: 'Something went wrong.', done: true }));
    }

    await reloadAfterStream(streamed, failed, stanceRef.current === 'concede' ? 'correction' : 'defense');
  };

  const dispute: DisputeApi = {
    verdictFor: (m) => localVerdicts[m.id] ?? m.feedback_verdict ?? undefined,
    approve,
    draft: challengeDraft,
    openDraft: (messageId, verdict) => setChallengeDraft({ messageId, verdict, reasons: [], note: '' }),
    setDraft: setChallengeDraft,
    submit: () => {
      if (challengeDraft) challenge(challengeDraft);
    },
    busy: !!live,
  };

  return (
    <VideoViewerProvider>
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh' }}>
      <header style={{ borderBottom: '1px solid var(--border)', background: 'var(--surface)' }}>
        <div
          className="chat-wrap"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 20,
            paddingBlock: 16,
          }}
        >
          <div style={{ minWidth: 0 }}>
            <button
              className="btn btn-ghost btn-sm"
              style={{ border: 'none', marginBottom: 6 }}
              onClick={() => chat && navigate(`/projects/${chat.project_id}`)}
            >
              ← Back to project
            </button>
            <h2 style={{ fontSize: 17 }}>{chat?.title}</h2>
            {chat && <FilterSummary spec={chat.filter_spec} />}
          </div>
          {chat && <ScopeCount spec={chat.filter_spec} />}
        </div>
      </header>

      <div ref={scrollRef} className="chat-body" style={{ flex: 1, overflow: 'auto', paddingBlock: 24 }}>
        <div className="chat-wrap">
          {messages.length === 0 && !live && (
            <div className="card" style={{ padding: 28, background: 'var(--pastel-green)', border: 'none' }}>
              <h3 style={{ marginBottom: 6 }}>Ask about this data slice</h3>
              <p className="muted" style={{ fontSize: '0.85em' }}>
                Quantitative — “How many videos by retailer?” · “Trend of negative findability by month”.
                <br />
                Qualitative — “What do shoppers say about pricing?” · “Why did they switch brands?”
                Answers are scoped to the locked filters above and cite the source videos.
              </p>
              <Suggestions items={STARTER_PROMPTS} onAsk={send} busy={!!live} />
            </div>
          )}

          {messages.map((m, i) => (
            <MessageBubble
              key={`${m.id}-${i}`}
              m={m}
              isLast={i === messages.length - 1}
              onAsk={send}
              busy={!!live}
              dispute={dispute}
            />
          ))}

          {live && <LiveBubble live={live} />}
        </div>
      </div>

      <div style={{ borderTop: '1px solid var(--border)', background: 'var(--surface)' }}>
        <div className="chat-wrap stack" style={{ paddingBlock: 16, gap: 12 }}>
          <div className="row spread" style={{ flexWrap: 'wrap', gap: 12 }}>
            <ModeSelector mode={mode} onChange={setMode} disabled={!!live} />
            <FontSizeSelector scale={fontScale} onChange={setFontScale} />
          </div>
          <div className="row">
            <textarea
              className="textarea chat-input"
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
            <button className="btn btn-primary" onClick={() => send()} disabled={!question.trim() || !!live}>
              {live ? <span className="spinner" /> : 'Send'}
            </button>
          </div>
        </div>
      </div>
    </div>
    </VideoViewerProvider>
  );
}

function MessageBubble({
  m,
  isLast,
  onAsk,
  busy,
  dispute,
}: {
  m: Message;
  isLast?: boolean;
  onAsk?: (q: string) => void;
  busy?: boolean;
  dispute?: DisputeApi;
}) {
  if (m.role === 'user') {
    const isCritique = m.kind === 'critique';
    return (
      <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 16 }}>
        <div className={isCritique ? 'critique-bubble' : ''} style={
          isCritique
            ? undefined
            : {
                background: 'var(--pastel-lavender)',
                padding: '10px 14px',
                borderRadius: '14px 14px 4px 14px',
                maxWidth: '75%',
              }
        }>
          {isCritique && <div className="critique-label">Your objection</div>}
          {m.content}
        </div>
      </div>
    );
  }

  const isRebuttal = m.kind === 'defense' || m.kind === 'correction';
  return (
    <div style={{ marginBottom: 22 }}>
      <div className={`card fade-in${isRebuttal ? ` reasoning-card ${m.kind}` : ''}`} style={{ padding: 18 }}>
        {isRebuttal && <ReasoningHeader kind={m.kind as 'defense' | 'correction'} />}
        {m.content && <Markdown>{m.content}</Markdown>}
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

      {/* Approval / Challenge bar — on every real answer (incl. defenses/corrections),
          but not on interrupted stubs with no id. */}
      {dispute && m.id > 0 && <ApprovalBar m={m} dispute={dispute} />}

      {isLast && onAsk && (m.result_snapshot?.suggestions?.length ?? 0) > 0 && (
        <Suggestions items={m.result_snapshot!.suggestions!} onAsk={onAsk} busy={!!busy} />
      )}
    </div>
  );
}

/** Little labelled header shown atop a defense/correction "reasoning" card. */
function ReasoningHeader({ kind }: { kind: 'defense' | 'correction' }) {
  const defend = kind === 'defense';
  return (
    <div className="reasoning-head">
      <span className="reasoning-icon" aria-hidden="true">
        {defend ? (
          // gavel
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="m14 13-7.5 7.5a2.12 2.12 0 0 1-3-3L11 10" />
            <path d="m16 16 6-6" /><path d="m8 8 6-6" /><path d="m9 7 8 8" /><path d="m21 11-8-8" />
          </svg>
        ) : (
          // refresh / corrected
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M3 12a9 9 0 0 1 15-6.7L21 8" /><path d="M21 3v5h-5" />
            <path d="M21 12a9 9 0 0 1-15 6.7L3 16" /><path d="M3 21v-5h5" />
          </svg>
        )}
      </span>
      <span className="reasoning-title">{defend ? 'Standing by the answer' : 'Revised answer'}</span>
    </div>
  );
}

const REASON_CHIPS = [
  'The numbers look wrong',
  'Missed key nuance',
  'Not grounded in the data',
  'Wrong interpretation',
  'Too vague',
  'Contradicts what I know',
];

/** Three-way approval bar; opens an inline reason capture on a dispute. */
function ApprovalBar({ m, dispute }: { m: Message; dispute: DisputeApi }) {
  const verdict = dispute.verdictFor(m);
  const draftOpen = dispute.draft?.messageId === m.id;

  if (draftOpen && dispute.draft) {
    return <ReasonCapture dispute={dispute} draft={dispute.draft} />;
  }

  if (verdict === 'approved') {
    return <div className="verdict-pill approved">✓ You approved this answer</div>;
  }
  // Already disputed (reservation/disagree) — the rebuttal thread continues below,
  // and that turn carries its own bar, so don't repeat this one.
  if (verdict === 'reservation' || verdict === 'disagree') {
    return <div className="verdict-pill disputed">You flagged this — see the response below</div>;
  }

  return (
    <div className="approval-bar">
      <span className="approval-q">Does this hold up?</span>
      <div className="approval-actions">
        <button className="ab-btn approve" disabled={dispute.busy} onClick={() => dispute.approve(m.id)}>
          Looks right
        </button>
        <button
          className="ab-btn reserve"
          disabled={dispute.busy}
          onClick={() => dispute.openDraft(m.id, 'reservation')}
        >
          Not convinced
        </button>
        <button
          className="ab-btn disagree"
          disabled={dispute.busy}
          onClick={() => dispute.openDraft(m.id, 'disagree')}
        >
          I disagree
        </button>
      </div>
    </div>
  );
}

/** Quick reason chips + optional note for a dispute, then fire the challenge. */
function ReasonCapture({ dispute, draft }: { dispute: DisputeApi; draft: ChallengeDraft }) {
  const toggle = (r: string) => {
    const has = draft.reasons.includes(r);
    dispute.setDraft({
      ...draft,
      reasons: has ? draft.reasons.filter((x) => x !== r) : [...draft.reasons, r],
    });
  };
  return (
    <div className="reason-capture">
      <div className="rc-head">
        {draft.verdict === 'disagree' ? 'What’s wrong with this answer?' : 'What gives you pause?'}
      </div>
      <div className="rc-chips">
        {REASON_CHIPS.map((r) => (
          <button
            key={r}
            type="button"
            className={`rc-chip${draft.reasons.includes(r) ? ' on' : ''}`}
            onClick={() => toggle(r)}
          >
            {r}
          </button>
        ))}
      </div>
      <textarea
        className="textarea"
        rows={2}
        placeholder="Add detail (optional) — the more specific, the sharper the response."
        value={draft.note}
        onChange={(e) => dispute.setDraft({ ...draft, note: e.target.value })}
        style={{ resize: 'none', marginTop: 10 }}
      />
      <div className="rc-actions">
        <button className="btn btn-ghost btn-sm" onClick={() => dispute.setDraft(null)} disabled={dispute.busy}>
          Cancel
        </button>
        <button
          className="btn btn-primary btn-sm"
          onClick={dispute.submit}
          disabled={dispute.busy || (draft.reasons.length === 0 && !draft.note.trim())}
        >
          {dispute.busy ? <span className="spinner" /> : 'Send objection'}
        </button>
      </div>
    </div>
  );
}

function LiveBubble({ live }: { live: Live }) {
  const kind = live.stance ? (live.stance === 'concede' ? 'correction' : 'defense') : undefined;
  return (
    <div style={{ marginBottom: 22 }}>
      <div className={`card${kind ? ` reasoning-card ${kind}` : ''}`} style={{ padding: 18 }}>
        {kind && <ReasoningHeader kind={kind} />}
        {!live.content && live.status && (
          <div className="row faint" style={{ fontSize: 13 }}>
            <span className="spinner" /> {live.status}
          </div>
        )}
        {live.content && <Markdown>{live.content}</Markdown>}
        {live.sources && live.sources.length > 0 && <Sources sources={live.sources} />}
        {live.sql && <SqlDisclosure sql={live.sql} />}
      </div>
      {live.suggestions && live.suggestions.length > 0 && (
        <Suggestions items={live.suggestions} onAsk={() => {}} busy />
      )}
    </div>
  );
}

const FONT_SCALE_KEY = 'reader-scale';
const FONT_OPTIONS: { label: string; scale: number; hint: string }[] = [
  { label: 'S', scale: 0.9, hint: 'Small' },
  { label: 'M', scale: 1.0, hint: 'Medium (default)' },
  { label: 'L', scale: 1.15, hint: 'Large' },
  { label: 'XL', scale: 1.3, hint: 'Extra large' },
];

/** Read the saved reading scale, clamped to the supported range. */
function readStoredScale(): number {
  try {
    const v = Number(localStorage.getItem(FONT_SCALE_KEY));
    return v >= 0.9 && v <= 1.3 ? v : 1;
  } catch {
    return 1;
  }
}

/** Segmented control to pick reading font size; applies app-wide via --reader-scale. */
function FontSizeSelector({ scale, onChange }: { scale: number; onChange: (s: number) => void }) {
  return (
    <div className="row" style={{ gap: 8, alignItems: 'center' }}>
      <span className="faint" style={{ fontSize: 11.5 }}>Text size</span>
      <div className="mode-seg" role="tablist" aria-label="Text size">
        {FONT_OPTIONS.map((o) => (
          <button
            key={o.label}
            type="button"
            role="tab"
            aria-selected={Math.abs(scale - o.scale) < 0.01}
            className={`mode-seg-btn${Math.abs(scale - o.scale) < 0.01 ? ' active' : ''}`}
            onClick={() => onChange(o.scale)}
            title={o.hint}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

const MODE_OPTIONS: { id: RetrievalMode; label: string; hint: string }[] = [
  { id: 'light', label: 'Light', hint: 'Fastest — a quick read from the most relevant excerpts' },
  { id: 'medium', label: 'Medium', hint: 'Balanced depth (default)' },
  { id: 'deep', label: 'Deep', hint: 'Widest evidence + most capable model (slower)' },
];

/** Segmented control to pick qualitative retrieval depth for the next question. */
function ModeSelector({
  mode,
  onChange,
  disabled,
}: {
  mode: RetrievalMode;
  onChange: (m: RetrievalMode) => void;
  disabled: boolean;
}) {
  return (
    <div className="row" style={{ gap: 8, alignItems: 'center' }}>
      <span className="faint" style={{ fontSize: 11.5 }}>Answer depth</span>
      <div className="mode-seg" role="tablist" aria-label="Answer depth">
        {MODE_OPTIONS.map((o) => (
          <button
            key={o.id}
            type="button"
            role="tab"
            aria-selected={mode === o.id}
            className={`mode-seg-btn${mode === o.id ? ' active' : ''}`}
            onClick={() => onChange(o.id)}
            disabled={disabled}
            title={o.hint}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Clickable follow-up prompt chips shown beneath an answer (and on empty state). */
function Suggestions({
  items,
  onAsk,
  busy,
}: {
  items: string[];
  onAsk: (q: string) => void;
  busy: boolean;
}) {
  if (!items.length) return null;
  return (
    <div className="suggestions">
      <span className="suggestions-label">Ask next</span>
      <div className="suggestions-row">
        {items.map((s, i) => (
          <button
            key={i}
            type="button"
            className="suggestion-chip"
            disabled={busy}
            onClick={() => onAsk(s)}
            title={s}
          >
            {s}
          </button>
        ))}
      </div>
    </div>
  );
}

function Sources({ sources }: { sources: Source[] }) {
  const [open, setOpen] = useState(false);
  const { request } = useVideoViewer();
  useEffect(() => {
    request(sources.map((s) => s.video_id));
  }, [sources, request]);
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
                <span className="row" style={{ gap: 8, alignItems: 'center' }}>
                  <span style={{ fontWeight: 600 }}>Video #{s.video_id}</span>
                  <ViewVideoButton id={s.video_id} />
                </span>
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
