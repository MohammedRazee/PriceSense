import { http } from './client'

export const authApi = {
  async login(email, password) {
    const params = new URLSearchParams()
    params.append('username', email)
    params.append('password', password)
    const res = await http.post('/auth/login', params, {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    })
    return res.data
  },

  async register(email, password, fullName) {
    const res = await http.post('/auth/register', {
      email,
      password,
      full_name: fullName,
    })
    return res.data
  },

  async me(token) {
    const res = await http.get('/auth/me', {
      headers: { Authorization: `Bearer ${token}` },
    })
    return res.data
  },
}
