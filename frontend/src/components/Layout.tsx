import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from '../lib/auth';

export function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  return (
    <div style={{ display: 'flex', height: '100vh', overflow: 'hidden' }}>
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
        <div
          onClick={() => navigate('/')}
          style={{ cursor: 'pointer', padding: '4px 8px 18px', display: 'flex', gap: 10, alignItems: 'center' }}
        >
          <div
            style={{
              width: 30,
              height: 30,
              borderRadius: 9,
              background:
                'linear-gradient(135deg, var(--pastel-lavender), var(--pastel-blue))',
              display: 'grid',
              placeItems: 'center',
              fontWeight: 800,
              color: 'var(--lavender-deep)',
            }}
          >
            M
          </div>
          <div style={{ fontWeight: 700, fontSize: 15 }}>Meta Insights</div>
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

      <main style={{ flex: 1, overflow: 'auto' }}>
        <Outlet />
      </main>
    </div>
  );
}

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
