import axios from 'axios'

const BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000'
export const WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8000/ws'

const TOKEN_KEY = 'sre-token'
export const tokenStore = {
  get: () => { try { return sessionStorage.getItem(TOKEN_KEY) } catch { return null } },
  set: (t) => { try { sessionStorage.setItem(TOKEN_KEY, t) } catch { /* private mode */ } },
  clear: () => { try { sessionStorage.removeItem(TOKEN_KEY) } catch { /* ignore */ } },
}

export const api = axios.create({ baseURL: BASE, timeout: 20000 })

api.interceptors.request.use((cfg) => {
  const token = tokenStore.get()
  if (token) cfg.headers.Authorization = `Bearer ${token}`
  return cfg
})

let onUnauthorized = () => {}
export const setUnauthorizedHandler = (fn) => { onUnauthorized = fn }

api.interceptors.response.use(
  (r) => r,
  (err) => {
    const url = err.config?.url || ''
    if (err.response?.status === 401 && tokenStore.get() && !url.includes('/api/auth/login')) onUnauthorized()
    return Promise.reject(err)
  },
)

/** Turn the backend's {error:{code,message,details}} envelope into one readable string. */
export function errorMessage(err, fallback = 'Something went wrong') {
  const e = err?.response?.data?.error
  if (e?.message) {
    const details = Array.isArray(e.details) && e.details.length
      ? ` (${e.details.map((d) => `${d.field}: ${d.message}`).join('; ')})`
      : ''
    return e.message + details
  }
  if (err?.code === 'ERR_NETWORK') return 'Cannot reach the API. Is the backend running?'
  if (err?.code === 'ECONNABORTED') return 'The request timed out'
  return fallback
}

/** Download a file from an authenticated endpoint (a plain link cannot send the bearer token). */
export async function downloadFile(path, params, fallbackName) {
  const res = await api.get(path, { params, responseType: 'blob' })
  const match = /filename="?([^";]+)"?/i.exec(res.headers['content-disposition'] || '')
  const url = URL.createObjectURL(res.data)
  const a = document.createElement('a')
  a.href = url
  a.download = match ? match[1] : fallbackName
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}