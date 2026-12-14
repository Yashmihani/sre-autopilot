import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import {
  Activity, AlertTriangle, Bot, FileText, LayoutDashboard, LogOut, Menu, Moon, Search, Settings,
  ShieldCheck, Sun, X,
} from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { useLive } from '../context/LiveContext'
import { useTheme } from '../context/ThemeContext'
import { useApi } from '../hooks/useApi'
import useClickOutside from '../hooks/useClickOutside'
import EnvBadges from '../components/common/EnvBadges'
import NotificationMenu from '../components/common/NotificationMenu'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/incidents', label: 'Incidents', icon: AlertTriangle },
  { to: '/agents', label: 'AI Agents', icon: Bot },
  { to: '/monitoring', label: 'Monitoring', icon: Activity },
  { to: '/reports', label: 'RCA Reports', icon: FileText },
  { to: '/approvals', label: 'Approvals', icon: ShieldCheck, badge: true },
  { to: '/settings', label: 'Settings', icon: Settings },
]

function SidebarContent({ onNavigate }) {
  const { user } = useAuth()
  const { subscribe } = useLive()
  const pending = useApi('/api/remediation/approvals', { params: { status: 'pending' }, interval: 20000 })
  const refresh = pending.refresh
  useEffect(() => subscribe((m) => { if (m.type?.startsWith('approval.')) refresh() }), [subscribe, refresh])
  const count = Array.isArray(pending.data) ? pending.data.length : 0

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 items-center gap-2.5 border-b border-line px-5">
        <div className="grid h-7 w-7 place-items-center rounded-lg bg-accent text-white dark:text-bg"><Activity className="h-4 w-4" /></div>
        <span className="text-[15px] font-semibold tracking-tight">SRE-Autopilot</span>
      </div>
      <nav className="flex-1 space-y-0.5 p-3" aria-label="Main">
        {NAV.map(({ to, label, icon: Icon, end, badge }) => (
          <NavLink
            key={to} to={to} end={end} onClick={onNavigate}
            className={({ isActive }) =>
              `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors duration-150 ${
                isActive ? 'bg-accent/10 text-accent' : 'text-muted hover:bg-bg-2 hover:text-ink'}`}
          >
            <Icon className="h-[18px] w-[18px]" />
            <span className="flex-1">{label}</span>
            {badge && count > 0 && (
              <span className="rounded-full bg-warn/15 px-1.5 text-xs font-semibold text-warn">{count}</span>
            )}
          </NavLink>
        ))}
      </nav>
      <div className="border-t border-line p-4">
        <p className="truncate text-sm font-medium">{user.username}</p>
        <p className="text-xs capitalize text-muted">{user.role}</p>
      </div>
    </div>
  )
}

function UserMenu() {
  const { user, logout } = useAuth()
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useClickOutside(ref, () => setOpen(false))
  return (
    <div className="relative" ref={ref}>
      <button
        type="button" aria-label="Account menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}
        className="grid h-9 w-9 place-items-center rounded-full bg-accent/15 text-sm font-semibold uppercase text-accent transition-colors hover:bg-accent/25"
      >
        {user.username.slice(0, 1)}
      </button>
      {open && (
        <div className="card absolute right-0 z-30 mt-2 w-56 overflow-hidden shadow-pop">
          <div className="border-b border-line px-4 py-3">
            <p className="truncate text-sm font-medium">{user.username}</p>
            <p className="truncate text-xs text-muted">{user.email}</p>
            <p className="mt-0.5 text-xs capitalize text-muted">{user.role}</p>
          </div>
          <button
            type="button" onClick={logout}
            className="flex w-full items-center gap-2 px-4 py-2.5 text-sm text-muted transition-colors hover:bg-bg-2 hover:text-ink"
          >
            <LogOut className="h-4 w-4" /> Sign out
          </button>
        </div>
      )}
    </div>
  )
}

function LiveDot() {
  const { status } = useLive()
  const style = { live: ['bg-ok', 'Live updates connected'], connecting: ['bg-warn', 'Connecting...'], offline: ['bg-muted', 'Live updates offline'] }[status]
  return (
    <span title={style[1]} className="hidden items-center gap-1.5 text-xs text-muted sm:flex">
      <span className={`h-2 w-2 rounded-full ${style[0]}`} />
      {status === 'live' ? 'Live' : status === 'connecting' ? 'Connecting' : 'Offline'}
    </span>
  )
}

function Topbar({ onMenu }) {
  const navigate = useNavigate()
  const { dark, setTheme } = useTheme()
  const [q, setQ] = useState('')
  const submit = (e) => {
    e.preventDefault()
    const v = q.trim()
    if (v) navigate(`/incidents?q=${encodeURIComponent(v)}`)
  }
  return (
    <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-line bg-bg/80 px-4 backdrop-blur md:px-6">
      <button type="button" aria-label="Open menu" onClick={onMenu} className="grid h-9 w-9 place-items-center rounded-lg text-muted hover:bg-bg-2 md:hidden">
        <Menu className="h-5 w-5" />
      </button>
      <form onSubmit={submit} role="search" className="relative w-full max-w-xs">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
        <input
          value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search incidents" placeholder="Search incidents"
          className="h-9 w-full rounded-lg border border-line bg-card pl-9 pr-3 text-sm placeholder:text-muted/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
        />
      </form>
      <div className="ml-auto flex items-center gap-2 md:gap-3">
        <div className="hidden lg:block"><EnvBadges /></div>
        <LiveDot />
        <button
          type="button" aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
          onClick={() => setTheme(dark ? 'light' : 'dark')}
          className="grid h-9 w-9 place-items-center rounded-lg text-muted transition-colors hover:bg-bg-2 hover:text-ink"
        >
          {dark ? <Sun className="h-[18px] w-[18px]" /> : <Moon className="h-[18px] w-[18px]" />}
        </button>
        <NotificationMenu />
        <UserMenu />
      </div>
    </header>
  )
}

export default function AppLayout() {
  const [drawer, setDrawer] = useState(false)
  return (
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 border-r border-line bg-card md:block">
        <SidebarContent />
      </aside>
      {drawer && (
        <div className="fixed inset-0 z-40 md:hidden">
          <div className="absolute inset-0 bg-black/40" onClick={() => setDrawer(false)} />
          <aside className="absolute inset-y-0 left-0 w-64 border-r border-line bg-card shadow-pop">
            <button type="button" aria-label="Close menu" onClick={() => setDrawer(false)} className="absolute right-3 top-3 text-muted">
              <X className="h-5 w-5" />
            </button>
            <SidebarContent onNavigate={() => setDrawer(false)} />
          </aside>
        </div>
      )}
      <div className="md:pl-60">
        <Topbar onMenu={() => setDrawer(true)} />
        <div className="border-b border-line bg-bg-2 px-4 py-2 lg:hidden"><EnvBadges /></div>
        <main className="mx-auto max-w-7xl p-4 md:p-6"><Outlet /></main>
      </div>
    </div>
  )
}