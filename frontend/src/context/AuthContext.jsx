import { createContext, useContext, useState, useEffect, useCallback } from 'react'
import { authApi } from '../api/auth'

const AuthContext = createContext(null)

/**
 * Read the initial token from either:
 *   1. ?token= query param in the URL  — set by the Shopify OAuth callback redirect
 *   2. localStorage 'ps_token'         — set by the normal login flow
 *
 * If a token is found in the URL we persist it to localStorage immediately
 * and strip it from the URL so it doesn't linger in browser history.
 */
function getInitialToken() {
  const params = new URLSearchParams(window.location.search)
  const urlToken = params.get('token')
  if (urlToken) {
    localStorage.setItem('ps_token', urlToken)
    // Remove ?token= from the URL without triggering a page reload
    params.delete('token')
    const newSearch = params.toString()
    const newUrl = window.location.pathname + (newSearch ? `?${newSearch}` : '')
    window.history.replaceState({}, '', newUrl)
    return urlToken
  }
  return localStorage.getItem('ps_token') || null
}

export function AuthProvider({ children }) {
  const [token, setToken]     = useState(getInitialToken)
  const [user, setUser]       = useState(null)
  const [loading, setLoading] = useState(true)  // true until first /me check resolves

  // Whenever the token changes, fetch /me to populate user state
  useEffect(() => {
    if (!token) {
      setUser(null)
      setLoading(false)
      return
    }
    setLoading(true)
    authApi.me(token)
      .then(u => setUser(u))
      .catch(() => {
        // Token invalid / expired — clear everything
        setToken(null)
        setUser(null)
        localStorage.removeItem('ps_token')
      })
      .finally(() => setLoading(false))
  }, [token])

  const login = useCallback(async (email, password) => {
    const data = await authApi.login(email, password)
    localStorage.setItem('ps_token', data.access_token)
    setToken(data.access_token)
    return data
  }, [])

  const register = useCallback(async (email, password, fullName) => {
    return authApi.register(email, password, fullName)
  }, [])

  const logout = useCallback(() => {
    localStorage.removeItem('ps_token')
    setToken(null)
    setUser(null)
  }, [])

  return (
    <AuthContext.Provider value={{ token, user, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  )
}

// Convenience hook
export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}
