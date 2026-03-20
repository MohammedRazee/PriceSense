import { http } from './client'

export const productsApi = {
  list:   ()           => http.get('/products/').then(r => r.data),
  get:    (id)         => http.get(`/products/${id}`).then(r => r.data),
  create: (body)       => http.post('/products/', body).then(r => r.data),
  update: (id, body)   => http.patch(`/products/${id}`, body).then(r => r.data),
  remove: (id)         => http.delete(`/products/${id}`).then(r => r.data),
}
