import { http } from './client'

export const competitorsApi = {
  // Backend route: GET /competitors/product/{product_id}
  listByProduct: (productId)  => http.get(`/competitors/product/${productId}`).then(r => r.data),
  get:           (id)         => http.get(`/competitors/${id}`).then(r => r.data),
  create:        (body)       => http.post('/competitors/', body).then(r => r.data),
  update:        (id, body)   => http.patch(`/competitors/${id}`, body).then(r => r.data),
  remove:        (id)         => http.delete(`/competitors/${id}`).then(r => r.data),
}
