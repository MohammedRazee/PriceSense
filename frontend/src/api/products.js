import { http } from './client'

export const productsApi = {
  list:      (tag)         => http.get('/products/', { params: tag ? { tag } : {} }).then(r => r.data),
  listTags:  ()            => http.get('/products/tags').then(r => r.data),
  get:       (id)          => http.get(`/products/${id}`).then(r => r.data),
  create:    (body)        => http.post('/products/', body).then(r => r.data),
  update:    (id, body)    => http.patch(`/products/${id}`, body).then(r => r.data),
  remove:    (id)          => http.delete(`/products/${id}`).then(r => r.data),

  // Kick off Tier 2 competitor discovery for a single product.
  // Works for manually created products with no site_id.
  // Returns 202 immediately — poll competitors after a few seconds.
  discover:  (id)          => http.post(`/products/${id}/discover`).then(r => r.data),
}
