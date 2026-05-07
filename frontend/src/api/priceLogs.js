import { http } from './client'

// Backend route: GET /price-logs/competitor/{competitor_id}
export const priceLogsApi = {
  list: (competitorId) => http.get(`/price-logs/competitor/${competitorId}`).then(r => r.data),
}