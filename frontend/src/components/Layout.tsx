import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../lib/auth';

export function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  return (
    <div className="app-shell" style={{ display: 'flex', height: '100vh', overflow: 'hidden' }}>
      <aside
        style={{
          width: 232,
          background: 'var(--surface)',
          borderRight: '1px solid var(--border)',
          padding: '20px 16px',
          display: 'flex',
          flexDirection: 'column',
          gap: 4,
        }}
      >
        <div className="app-brand" onClick={() => navigate('/')}>
          <img src="/nailbiter-logo.png" alt="Nailbiter" />
          <span className="meta">META</span>
        </div>

        <NavItem to="/" label="Projects" icon="▦" end />
        <NavItem to="/explore" label="Explore data" icon="◷" />

        <div style={{ marginTop: 'auto' }}>
          <div
            style={{
              padding: 12,
              borderRadius: 'var(--radius-sm)',
              background: 'var(--pastel-lavender)',
            }}
          >
            <div style={{ fontWeight: 600, fontSize: 13 }}>{user?.name}</div>
            <div className="faint" style={{ fontSize: 12, marginBottom: 8 }}>
              {user?.email}
            </div>
            <button className="btn btn-ghost btn-sm" style={{ width: '100%' }} onClick={logout}>
              Sign out
            </button>
          </div>
        </div>
      </aside>

      <main className="app-main">
        <div className="app-bubbles" aria-hidden="true">
          {BUBBLES.map((b, i) => (
            <span
              key={i}
              className={`bubble b${i % 4}`}
              style={{
                left: b.left,
                ['--sz' as string]: b.size,
                ['--dur' as string]: b.dur,
                ['--delay' as string]: b.delay,
                ['--drift' as string]: b.drift,
                ['--bmax' as string]: b.bmax,
              } as React.CSSProperties}
            />
          ))}
        </div>
        <div className="app-main-inner">
          <Outlet />
        </div>
      </main>
    </div>
  );
}

/** Static config for the ambient background bubbles (pure CSS animation). */
const BUBBLES = [
  { left: '8%', size: '150px', dur: '28s', delay: '0s', drift: '30px', bmax: '0.5' },
  { left: '24%', size: '90px', dur: '22s', delay: '-6s', drift: '-24px', bmax: '0.45' },
  { left: '46%', size: '190px', dur: '34s', delay: '-14s', drift: '20px', bmax: '0.4' },
  { left: '63%', size: '110px', dur: '25s', delay: '-3s', drift: '-30px', bmax: '0.5' },
  { left: '78%', size: '140px', dur: '30s', delay: '-18s', drift: '26px', bmax: '0.42' },
  { left: '90%', size: '80px', dur: '20s', delay: '-9s', drift: '-18px', bmax: '0.5' },
];

function NavItem({
  to,
  label,
  icon,
  end,
}: {
  to: string;
  label: string;
  icon: string;
  end?: boolean;
}) {
  return (
    <NavLink
      to={to}
      end={end}
      style={({ isActive }) => ({
        display: 'flex',
        alignItems: 'center',
        gap: 10,
        padding: '9px 12px',
        borderRadius: 'var(--radius-sm)',
        color: isActive ? 'var(--lavender-deep)' : 'var(--ink-soft)',
        background: isActive ? 'var(--pastel-lavender)' : 'transparent',
        fontWeight: isActive ? 600 : 500,
        fontSize: 14,
      })}
    >
      <span style={{ fontSize: 15 }}>{icon}</span>
      {label}
    </NavLink>
  );
}
