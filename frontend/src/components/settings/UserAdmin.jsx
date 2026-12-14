import { api, errorMessage } from '../../lib/api'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { useApi } from '../../hooks/useApi'
import { INPUT } from '../../lib/ui'
import { formatDateTime } from '../../lib/format'
import { Badge } from '../common/Badge'
import { ErrorState } from '../common/States'
import { Skeleton } from '../common/Skeleton'

export default function UserAdmin() {
  const { user: me } = useAuth()
  const toast = useToast()
  const users = useApi('/api/admin/users')

  async function change(u, path, body, ok) {
    try {
      await api.patch(`/api/admin/users/${u.id}/${path}`, body)
      toast.success(ok, u.username)
    } catch (err) {
      toast.error('Could not update the user', errorMessage(err))
    } finally { users.refresh() }
  }

  if (users.error && !users.data) return <ErrorState message={users.error} onRetry={users.reload} />
  if (!users.data) return <div className="space-y-3 p-5">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead><tr className="border-b border-line text-xs uppercase tracking-wide text-muted">
          <th className="px-5 py-2.5 font-medium">User</th><th className="px-3 py-2.5 font-medium">Role</th>
          <th className="px-3 py-2.5 font-medium">Status</th><th className="px-5 py-2.5 font-medium">Last login</th>
        </tr></thead>
        <tbody className="divide-y divide-line">
          {users.data.map((u) => {
            const self = u.id === me.id
            return (
              <tr key={u.id}>
                <td className="px-5 py-3"><p className="font-medium">{u.username}{self && <span className="ml-2 text-xs text-muted">(you)</span>}</p><p className="text-xs text-muted">{u.email}</p></td>
                <td className="px-3 py-3">
                  <select aria-label={`Role for ${u.username}`} value={u.role} disabled={self} className={INPUT}
                    onChange={(e) => change(u, 'role', { role: e.target.value }, 'Role updated')}>
                    <option value="viewer">viewer</option><option value="operator">operator</option><option value="admin">admin</option>
                  </select>
                </td>
                <td className="px-3 py-3">
                  <button type="button" disabled={self} onClick={() => change(u, 'active', { is_active: !u.is_active }, u.is_active ? 'User deactivated' : 'User activated')}
                    className="disabled:cursor-not-allowed disabled:opacity-60" title={self ? 'You cannot change your own status' : 'Click to toggle'}>
                    <Badge tone={u.is_active ? 'ok' : 'neutral'} dot>{u.is_active ? 'active' : 'inactive'}</Badge>
                  </button>
                </td>
                <td className="px-5 py-3 text-[13px] text-muted">{u.last_login_at ? formatDateTime(u.last_login_at) : 'never'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}