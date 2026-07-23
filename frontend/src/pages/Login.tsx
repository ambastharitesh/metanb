import { useEffect, useState } from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '../lib/auth';

type AuthMode = 'login' | 'register';

/** Nailbiter META wordmark — real Nailbiter logo + the "META" product sub-brand. */
function Wordmark() {
  return (
    <span className="wordmark">
      <img src="/nailbiter-logo.png" alt="Nailbiter" className="wordmark-logo" />
      <span className="meta">META</span>
    </span>
  );
}

export function Login() {
  const { user } = useAuth();
  const [authOpen, setAuthOpen] = useState(false);
  const [authMode, setAuthMode] = useState<AuthMode>('login');

  if (user) return <Navigate to="/" replace />;

  const openAuth = (m: AuthMode) => {
    setAuthMode(m);
    setAuthOpen(true);
  };

  return (
    <div className="landing">
      {/* Nav */}
      <nav className="lp-nav">
        <div className="lp-container lp-nav-inner">
          <Wordmark />
          <div className="lp-nav-links">
            <a href="#features">Features</a>
            <a href="#how">How it works</a>
            <a href="#showcase">Showcase</a>
          </div>
          <button className="btn btn-primary" onClick={() => openAuth('login')}>
            Sign in
          </button>
        </div>
      </nav>

      {/* Hero */}
      <header className="lp-hero">
        <div className="lp-container lp-hero-inner">
          <div>
            <span className="lp-eyebrow">A million shopper moments, one question away.</span>
            <h1 className="lp-h1">Turn shopper videos into answers.</h1>
            <p className="lp-sub">
              Filter over a million in-store shopper videos, then ask anything in plain English —
              quantitative and qualitative — and get cited, charted answers in seconds.
            </p>
            <div className="lp-cta-row">
              <button className="btn btn-primary btn-lg" onClick={() => openAuth('register')}>
                Get started
              </button>
              <button className="btn btn-ghost btn-lg" onClick={() => openAuth('login')}>
                Sign in
              </button>
            </div>
          </div>
          <img
            className="lp-hero-art"
            src="/landing-hero.png"
            alt="Shopper videos flowing into charts and insights"
            loading="eager"
          />
        </div>
      </header>

      {/* Stat bar */}
      <div className="lp-container">
        <div className="lp-stats">
          {[
            { v: '1M+', k: 'shopper videos' },
            { v: '2021–2026', k: 'coverage' },
            { v: 'Quant + qual', k: 'in one answer' },
            { v: 'Seconds', k: 'to an answer' },
          ].map((s) => (
            <div className="lp-stat" key={s.k}>
              <div className="v">{s.v}</div>
              <div className="k">{s.k}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Features */}
      <section id="features" className="lp-section">
        <div className="lp-container">
          <div className="lp-section-head">
            <div className="lp-kicker">What you can do</div>
            <h2 className="lp-h2">Everything you need to interrogate shopper behavior</h2>
            <p className="lp-lead">
              From a million raw videos to a cited answer — without writing a single query.
            </p>
          </div>
          <div className="lp-features-grid">
            {FEATURES.map((f) => (
              <div
                className="lp-feature"
                key={f.title}
                style={{
                  ['--tint' as string]: f.soft,
                  ['--tint-deep' as string]: f.deep,
                  ['--tint-ic' as string]: f.ic,
                } as React.CSSProperties}
              >
                <div className="lp-badge">{f.icon}</div>
                <h3>{f.title}</h3>
                <p>{f.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* How it works */}
      <section id="how" className="lp-section" style={{ background: 'var(--surface)' }}>
        <div className="lp-container">
          <div className="lp-section-head">
            <div className="lp-kicker">How it works</div>
            <h2 className="lp-h2">Three steps to an answer</h2>
          </div>
          <div className="lp-steps">
            {STEPS.map((s, i) => (
              <div className="lp-step" key={s.title} data-num={i + 1}>
                <div className="lp-step-num">{i + 1}</div>
                <h3>{s.title}</h3>
                <p>{s.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Showcase */}
      <section id="showcase" className="lp-section">
        <div className="lp-container">
          <div className="lp-section-head">
            <div className="lp-kicker">A closer look</div>
            <h2 className="lp-h2">Built for how researchers actually work</h2>
          </div>
          {SHOWCASE.map((row, i) => (
            <div className={`lp-showrow${i % 2 === 1 ? ' reverse' : ''}`} key={row.title}>
              <div className="lp-show-text">
                <h3>{row.title}</h3>
                <p>{row.body}</p>
              </div>
              <div className="lp-show-visual">{row.visual}</div>
            </div>
          ))}
        </div>
      </section>

      {/* Final CTA */}
      <section className="lp-section" style={{ paddingTop: 0 }}>
        <div className="lp-container">
          <div className="lp-cta">
            <h2>Start exploring over a million shopper videos</h2>
            <p>Lock a data slice, ask your question, and let Nailbiter META do the digging.</p>
            <div className="lp-cta-row" style={{ justifyContent: 'center' }}>
              <button className="btn btn-white btn-lg" onClick={() => openAuth('register')}>
                Get started
              </button>
              <button className="btn btn-ghost btn-lg" onClick={() => openAuth('login')}>
                Sign in
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="lp-footer">
        <div className="lp-container lp-footer-inner">
          <Wordmark />
          <span className="tag">A million shopper moments, one question away.</span>
          <span className="tag">© {new Date().getFullYear()} Nailbiter META</span>
        </div>
      </footer>

      {authOpen && (
        <AuthModal initialMode={authMode} onClose={() => setAuthOpen(false)} />
      )}
    </div>
  );
}

/** Login / register modal — reuses the auth context; registration stays open. */
function AuthModal({ initialMode, onClose }: { initialMode: AuthMode; onClose: () => void }) {
  const { login, register } = useAuth();
  const [mode, setMode] = useState<AuthMode>(initialMode);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      if (mode === 'login') await login(email, password);
      else await register(email, password, name);
      // On success the auth context updates and <Login> redirects to "/".
    } catch (err: any) {
      setError(err?.response?.data?.detail ?? 'Something went wrong.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-overlay" onMouseDown={onClose}>
      <div className="modal-card" onMouseDown={(e) => e.stopPropagation()}>
        <button className="modal-close" onClick={onClose} aria-label="Close">
          ×
        </button>
        <div style={{ marginBottom: 22 }}>
          <Wordmark />
          <p className="muted" style={{ marginTop: 8, fontSize: 14 }}>
            {mode === 'login' ? 'Welcome back — sign in to continue.' : 'Create your account to get started.'}
          </p>
        </div>

        <form onSubmit={submit} className="stack" style={{ gap: 14 }}>
          {mode === 'register' && (
            <div>
              <label className="label">Name</label>
              <input className="input" value={name} onChange={(e) => setName(e.target.value)} required />
            </div>
          )}
          <div>
            <label className="label">Email</label>
            <input
              type="email"
              className="input"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>
          <div>
            <label className="label">Password</label>
            <input
              type="password"
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>

          {error && (
            <div className="chip chip-rose" style={{ width: '100%', justifyContent: 'center' }}>
              {error}
            </div>
          )}

          <button className="btn btn-primary" disabled={busy} style={{ width: '100%' }}>
            {busy ? <span className="spinner" /> : mode === 'login' ? 'Sign in' : 'Create account'}
          </button>
        </form>

        <div style={{ marginTop: 16, textAlign: 'center' }}>
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => {
              setError('');
              setMode(mode === 'login' ? 'register' : 'login');
            }}
            style={{ border: 'none' }}
          >
            {mode === 'login' ? "Don't have an account? Register" : 'Have an account? Sign in'}
          </button>
        </div>
      </div>
    </div>
  );
}

/* ---- Static content ---- */

const icon = (path: JSX.Element) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    {path}
  </svg>
);

// Colors drawn from Nailbiter's brand palette: blue #046bd2, teal, gold, navy.
// `soft` tints the card, `deep` drives blobs/hover, `ic` is the icon color shown
// on the navy badge (echoing the logo mark).
const FEATURES = [
  {
    title: 'Explore & filter',
    body: 'Slice by client, retailer, category, country, findability and more — with live video counts as you refine.',
    soft: '#e6f0fb',
    deep: '#046bd2',
    ic: '#56a8ff',
    icon: icon(<><line x1="4" y1="6" x2="20" y2="6" /><line x1="7" y1="12" x2="17" y2="12" /><line x1="10" y1="18" x2="14" y2="18" /></>),
  },
  {
    title: 'Ask in plain English',
    body: 'Numbers and themes alike — no SQL required. Ask like you would a colleague who has watched every video.',
    soft: '#ddf1f2',
    deep: '#2a9aa2',
    ic: '#5fcad1',
    icon: icon(<><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" /></>),
  },
  {
    title: 'Hybrid retrieval',
    body: 'Blends database facts with semantically matched transcript moments — the quantitative and the qualitative in one answer.',
    soft: '#fbf4d6',
    deep: '#cba32f',
    ic: '#f0d861',
    icon: icon(<><circle cx="8" cy="8" r="5" /><circle cx="16" cy="16" r="5" /></>),
  },
  {
    title: 'Depth you control',
    body: 'Choose Light, Medium or Deep retrieval, get cited source videos on every claim, and export results to CSV.',
    soft: '#e9ebf7',
    deep: '#3a4aa0',
    ic: '#8ea0ee',
    icon: icon(<><line x1="4" y1="21" x2="4" y2="14" /><line x1="4" y1="10" x2="4" y2="3" /><line x1="12" y1="21" x2="12" y2="12" /><line x1="12" y1="8" x2="12" y2="3" /><line x1="20" y1="21" x2="20" y2="16" /><line x1="20" y1="12" x2="20" y2="3" /><line x1="1" y1="14" x2="7" y2="14" /><line x1="9" y1="8" x2="15" y2="8" /><line x1="17" y1="16" x2="23" y2="16" /></>),
  },
];

const STEPS = [
  { title: 'Lock a data slice', body: 'Pick the filters that define your scope — and watch the matching video count update live.' },
  { title: 'Ask anything', body: 'Type your question in natural language, from “how many by retailer?” to “why did shoppers hesitate?”.' },
  { title: 'Get grounded answers', body: 'Receive charts, tables and narrative — every qualitative claim cited back to the source videos.' },
];

const SHOWCASE = [
  {
    title: 'Filter a million videos to your exact scope',
    body: 'Multi-select every dimension and see the live count before you ask a thing — so you always know how much data your answer stands on.',
    visual: (
      <div className="mock stack" style={{ gap: 12 }}>
        <div className="mock-row" style={{ flexWrap: 'wrap', gap: 6 }}>
          <span className="mock-chip">Salty Snacks</span>
          <span className="mock-chip">Walmart</span>
          <span className="mock-chip">USA</span>
        </div>
        <div>
          <div className="mock-count">12,480</div>
          <div className="muted" style={{ fontSize: 12 }}>videos in scope</div>
        </div>
      </div>
    ),
  },
  {
    title: 'Answers with charts and tables, not walls of text',
    body: 'Quantitative questions come back as clean visuals and structured tables you can read at a glance — and export.',
    visual: (
      <div className="mock stack" style={{ gap: 12 }}>
        <div className="mock-bubble">Breakdown of videos by retailer</div>
        <div className="stack" style={{ gap: 8 }}>
          <div className="mock-bar"><span style={{ width: '90%' }} /></div>
          <div className="mock-bar"><span style={{ width: '62%' }} /></div>
          <div className="mock-bar"><span style={{ width: '38%' }} /></div>
        </div>
      </div>
    ),
  },
  {
    title: 'Every qualitative claim is cited',
    body: 'Themes and quotes are grounded in specific transcript moments, with the source videos one click away — collapsed until you want them.',
    visual: (
      <div className="mock stack" style={{ gap: 10 }}>
        <div className="mock-row spread" style={{ justifyContent: 'space-between' }}>
          <strong style={{ fontSize: 13 }}>Sources</strong>
          <span className="muted" style={{ fontSize: 12 }}>3</span>
        </div>
        <div className="mock-source">“…the price tag made me put it back…”</div>
        <div className="mock-source">“…couldn’t find the flavor I wanted…”</div>
      </div>
    ),
  },
  {
    title: 'Dial the depth to match the question',
    body: 'Light for a quick read, Deep for the widest evidence and the most capable model. You decide the tradeoff between speed and thoroughness.',
    visual: (
      <div className="mock stack" style={{ gap: 12 }}>
        <div className="mode-seg" style={{ alignSelf: 'flex-start' }}>
          <span className="mode-seg-btn">Light</span>
          <span className="mode-seg-btn active">Medium</span>
          <span className="mode-seg-btn">Deep</span>
        </div>
        <div className="stack" style={{ gap: 7 }}>
          <div className="mock-line" style={{ width: '100%' }} />
          <div className="mock-line" style={{ width: '82%' }} />
          <div className="mock-line" style={{ width: '68%' }} />
        </div>
      </div>
    ),
  },
];
