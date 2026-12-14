import { Link, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './context/AuthContext'
import { LiveProvider } from './context/LiveContext'
import { ThemeProvider } from './context/ThemeContext'
import { ToastProvider } from './context/ToastContext'
import RequireAuth from './components/common/RequireAuth'
import AppLayout from './layouts/AppLayout'
import Agents from './pages/Agents'
import Approvals from './pages/Approvals'
import Dashboard from './pages/Dashboard'
import IncidentDetail from './pages/IncidentDetail'
import Incidents from './pages/Incidents'
import Login from './pages/Login'
import Monitoring from './pages/Monitoring'
import Reports from './pages/Reports'
import Settings from './pages/Settings'

function NotFound() {
  return (
    <div className="py-20 text-center">
      <h1 className="text-xl font-semibold">Page not found</h1>
      <Link to="/" className="mt-3 inline-block text-sm text-accent hover:underline">Back to the dashboard</Link>
    </div>
  )
}

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <LiveProvider>
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route element={<RequireAuth><AppLayout /></RequireAuth>}>
                <Route index element={<Dashboard />} />
                <Route path="incidents" element={<Incidents />} />
                <Route path="incidents/:id" element={<IncidentDetail />} />
                <Route path="agents" element={<Agents />} />
                <Route path="monitoring" element={<Monitoring />} />
                <Route path="reports" element={<Reports />} />
                <Route path="approvals" element={<Approvals />} />
                <Route path="settings" element={<Settings />} />
                <Route path="*" element={<NotFound />} />
              </Route>
            </Routes>
          </LiveProvider>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  )
}