import { http } from './client'

// ── Sites (Tier 1) ────────────────────────────────────────────────────────────

export const sitesApi = {
  create:          (payload)  => http.post('/sites/', payload).then(r => r.data),
  list:            ()         => http.get('/sites/').then(r => r.data),
  get:             (siteId)   => http.get(`/sites/${siteId}`).then(r => r.data),
  crawl:           (siteId)   => http.post(`/sites/${siteId}/crawl`).then(r => r.data),
  remove:          (siteId)   => http.delete(`/sites/${siteId}`).then(r => r.data),

  // Tier 2
  discover:        (siteId)   => http.post(`/sites/${siteId}/discover`).then(r => r.data),
  discoveryStatus: (siteId)   => http.get(`/sites/${siteId}/discover/status`).then(r => r.data),

  // Full pipeline (T1→T2→T3)
  runPipeline:     (siteId)   => http.post(`/sites/${siteId}/run-pipeline`).then(r => r.data),
  pipelineStatus:  (siteId)   => http.get(`/sites/${siteId}/pipeline-status`).then(r => r.data),
}

// ── Analytics — Suggested Price ───────────────────────────────────────────────

export const suggestedPriceApi = {
  get: (productId) => http.get(`/analytics/products/${productId}/suggested-price`).then(r => r.data),
}

// ── Shopify Product Sync (Phase 3.2) ──────────────────────────────────────────

export const shopifyApi = {
  // Trigger a full product sync from the merchant's Shopify store.
  // POST /shopify/sync — returns ShopifySyncResult
  sync:        () => http.post('/shopify/sync').then(r => r.data),

  // List all previously synced Shopify products for the current merchant.
  // GET /shopify/products — returns ShopifyProductRead[]
  listProducts: () => http.get('/shopify/products').then(r => r.data),
}