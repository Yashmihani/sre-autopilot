import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { Skeleton } from './Skeleton'

export default function RequireAuth({ children }) {
  const { user, booting } = useAuth()
  const location = useLocation()
  if (booting) {
    return <div className="grid min-h-screen place-items-center"><Skeleton className="h-8 w-40" /></div>
  }
  if (!user) return <Navigate to="/login" replace state={{ from: location }} />
  return children
}