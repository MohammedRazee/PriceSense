import { http } from './client'

export const analyticsApi = {
  forCompetitor: (competitorId, { windowDays = 30, forecastDays = 7 } = {}) =>
    http
      .get(`/analytics/${competitorId}`, {
        params: { window_days: windowDays, forecast_days: forecastDays },
      })
      .then(r => r.data),

  forProduct: (productId, { windowDays = 30, forecastDays = 7 } = {}) =>
    http
      .get(`/analytics/product/${productId}`, {
        params: { window_days: windowDays, forecast_days: forecastDays },
      })
      .then(r => r.data),
}