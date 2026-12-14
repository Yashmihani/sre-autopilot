import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bell } from 'lucide-react'
import { useLive } from '../../context/LiveContext'
import useClickOutside from '../../hooks/useClickOutside'
import { timeAgo } from '../../lib/format'

const DOT = { crit: 'bg-crit', warn: 'bg-warn', ok: 'bg-ok', info: 'bg-info', neutral: 'bg-muted' }

export default function NotificationMenu() {
  const { notes, unread, markRead } = useLive()
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useClickOutside(ref, () => setOpen(false))

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        aria-label="Notifications"
        aria-expanded={open}
        onClick={() => { setOpen((o) => !o); if (!open) markRead() }}
        className="relative grid h-9 w-9 place-items-center rounded-lg text-muted transition-colors hover:bg-bg-2 hover:text-ink"
      >
        <Bell className="h-[18px] w-[18px]" />
        {unread > 0 && <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-crit" />}
      </button>
      {open && (
        <div className="card absolute right-0 z-30 mt-2 w-80 overflow-hidden shadow-pop">
          <div className="border-b border-line px-4 py-3 text-sm font-semibold">Notifications</div>
          {notes.length === 0 ? (
            <p className="px-4 py-8 text-center text-sm text-muted">Nothing yet. Live events appear here.</p>
          ) : (
            <ul className="max-h-96 overflow-y-auto">
              {notes.map((n) => (
                <li key={n.id}>
                  <Link to={n.to} onClick={() => setOpen(false)} className="flex gap-3 px-4 py-3 transition-colors hover:bg-bg-2">
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${DOT[n.tone] || DOT.neutral}`} />
                    <span className="min-w-0">
                      <span className="block text-sm font-medium">{n.title}</span>
                      {n.detail && <span className="block truncate text-[13px] text-muted">{n.detail}</span>}
                      <span className="block text-xs text-muted">{timeAgo(n.ts)}</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}