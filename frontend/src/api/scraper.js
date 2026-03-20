import { http } from './client'

// Backend route: POST /scrape/{competitor_id}
export const scraperApi = {
  trigger: (competitorId) => http.post(`/scrape/${competitorId}`).then(r => r.data),
}
