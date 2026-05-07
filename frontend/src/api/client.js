import axios from 'axios'

const BASE_URL = import.meta.env.VITE_API_BASE_URL || ''

export const http = axios.create({
  baseURL: `${BASE_URL}/api/v1`,
  headers: { 'Content-Type': 'application/json' },
})

// Attach Bearer token from localStorage on every request
http.interceptors.request.use(config => {
  const token = localStorage.getItem('ps_token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// Normalise error messages for UI consumption.
// If detail is an object (e.g. latch_failed response), preserve it on err.response
// so individual handlers can inspect it — don't flatten to a string.
http.interceptors.response.use(
  res => res,
  err => {
    const detail = err.response?.data?.detail
    if (typeof detail === 'object' && detail !== null && !Array.isArray(detail)) {
      // Preserve the full response so callers can check err.response.data.detail
      const error = new Error(detail.message || 'Request failed')
      error.response = err.response
      return Promise.reject(error)
    }
    const message =
      typeof detail === 'string'
        ? detail
        : Array.isArray(detail)
        ? detail.map(d => d.msg).join(', ')
        : err.message || 'Something went wrong'
    return Promise.reject(new Error(message))
  }
)
