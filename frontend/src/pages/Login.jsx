import { useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { Activity } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { errorMessage } from '../lib/api'
import Button from '../components/common/button'

const INPUT =
  'h-10 w-full rounded-lg border border-line bg-card px-3 text-sm text-ink placeholder:text-muted/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25'

export default function Login() {
  const { user, login, register } = useAuth()
  const location = useLocation()
  const [mode, setMode] = useState('login')
  const [form, setForm] = useState({ email: '', username: '', password: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (user) return <Navigate to={location.state?.from?.pathname || '/'} replace />

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const isLogin = mode === 'login'

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      if (isLogin) await login(form.email.trim(), form.password)
      else await register({ email: form.email.trim(), username: form.username.trim(), password: form.password })
    } catch (err) {
      setError(errorMessage(err, isLogin ? 'Sign in failed' : 'Registration failed'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid min-h-screen place-items-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center text-center">
          <div className="mb-3 grid h-11 w-11 place-items-center rounded-xl bg-accent text-white dark:text-bg"><Activity className="h-5 w-5" /></div>
          <h1 className="text-xl font-semibold tracking-tight">SRE-Autopilot</h1>
          <p className="mt-1 text-sm text-muted">Autonomous incident detection, analysis and recovery</p>
        </div>
        <div className="card p-6">
          <div className="mb-5 grid grid-cols-2 rounded-lg bg-bg-2 p-1 text-sm font-medium" role="tablist">
            {[['login', 'Sign in'], ['register', 'Create account']].map(([id, label]) => (
              <button
                key={id} type="button" role="tab" aria-selected={mode === id}
                onClick={() => { setMode(id); setError('') }}
                className={`rounded-md py-1.5 transition-colors ${mode === id ? 'bg-card text-ink shadow-card' : 'text-muted hover:text-ink'}`}
              >
                {label}
              </button>
            ))}
          </div>
          <form onSubmit={submit} className="space-y-4">
            <div>
              <label htmlFor="email" className="mb-1.5 block text-[13px] font-medium">Email</label>
              <input id="email" type="email" autoComplete="email" required value={form.email} onChange={set('email')} className={INPUT} />
            </div>
            {!isLogin && (
              <div>
                <label htmlFor="username" className="mb-1.5 block text-[13px] font-medium">Username</label>
                <input id="username" autoComplete="username" required minLength={3} maxLength={32} pattern="[A-Za-z0-9_.\-]+"
                  value={form.username} onChange={set('username')} className={INPUT} />
              </div>
            )}
            <div>
              <label htmlFor="password" className="mb-1.5 block text-[13px] font-medium">Password</label>
              <input id="password" type="password" required minLength={isLogin ? 1 : 8} maxLength={72}
                autoComplete={isLogin ? 'current-password' : 'new-password'}
                value={form.password} onChange={set('password')} className={INPUT} />
              {!isLogin && <p className="mt-1.5 text-xs text-muted">At least 8 characters, with a letter and a digit.</p>}
            </div>
            {error && <p role="alert" className="rounded-lg border border-crit/25 bg-crit/10 px-3 py-2 text-[13px] text-crit">{error}</p>}
            <Button type="submit" loading={busy} className="w-full">{isLogin ? 'Sign in' : 'Create account'}</Button>
          </form>
          {!isLogin && (
            <p className="mt-4 text-xs text-muted">New accounts get read-only access. An administrator can grant more.</p>
          )}
        </div>
      </div>
    </div>
  )
}