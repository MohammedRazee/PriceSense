import { Routes, Route, Navigate } from 'react-router-dom'
import { useAuth } from './context/AuthContext'

import Login            from './pages/Login'
import Register         from './pages/Register'
import Dashboard        from './pages/Dashboard'
import ProductDetail    from './pages/ProductDetail'
import CompetitorDetail from './pages/CompetitorDetail'
import Sites            from './pages/Sites'
import AppLayout        from './components/AppLayout'
import Spinner          from './components/Spinner'

// Redirects unauthenticated users to /login
function ProtectedRoute({ children }) {
  const { token, loading } = useAuth()
  if (loading) return <Spinner fullPage />
  if (!token)  return <Navigate to="/login" replace />
  return children
}

// Redirects already-logged-in users away from auth pages
function PublicRoute({ children }) {
  const { token, loading } = useAuth()
  if (loading) return <Spinner fullPage />
  if (token)   return <Navigate to="/" replace />
  return children
}

export default function App() {
  return (
    <Routes>
      {/* Public */}
      <Route path="/login"    element={<PublicRoute><Login /></PublicRoute>} />
      <Route path="/register" element={<PublicRoute><Register /></PublicRoute>} />

      {/* Protected — wrapped in shared sidebar layout */}
      <Route path="/" element={<ProtectedRoute><AppLayout /></ProtectedRoute>}>
        <Route index                   element={<Dashboard />} />
        <Route path="products/:id"     element={<ProductDetail />} />
        <Route path="competitors/:id"  element={<CompetitorDetail />} />
        <Route path="sites"            element={<Sites />} />
      </Route>

      {/* Catch-all */}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
