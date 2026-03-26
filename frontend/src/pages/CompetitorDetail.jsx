import { useState, useEffect, useCallback, useRef } from 'react'
import { useParams, Link } from 'react-router-dom'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Filler,
  Tooltip,
  Legend,
} from 'chart.js'
import { Line } from 'react-chartjs-2'
import { competitorsApi } from '../api/competitors'
import { analyticsApi } from '../api/analytics'
import { priceLogsApi } from '../api/priceLogs'
import { scraperApi } from '../api/scraper'
import Spinner from '../components/Spinner'

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip, Legend)

// ── Helpers ───────────────────────────────────────────────────────────────────

function fmt(price, currency = 'GBP') {
  if (price == null) return '—'
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency, maximumFractionDigits: 2 })
    .format(price)
}

function fmtDate(str) {
  if (!str) return '—'
  return new Date(str).toLocaleDateString('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
  })
}

function timeAgo(dateStr) {
  if (!dateStr) return 'Never'
  const diff = (Date.now() - new Date(dateStr).getTime()) / 1000
  if (diff < 60)    return 'Just now'
  if (diff < 3600)  return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return `${Math.floor(diff / 86400)}d ago`
}

// ── Stat tile ─────────────────────────────────────────────────────────────────

function StatTile({ label, value, sub, accent }) {
  return (
    <div className={`card p-4 ${accent ? 'border-indigo-200 bg-indigo-50' : ''}`}>
      <p className="text-xs font-medium text-slate-500 uppercase tracking-wide mb-1">{label}</p>
      <p className={`text-xl font-display font-bold ${accent ? 'text-indigo-700' : 'text-slate-900'}`}>
        {value}
      </p>
      {sub && <p className="text-xs text-slate-400 mt-0.5">{sub}</p>}
    </div>
  )
}

// ── Partial warning banner ────────────────────────────────────────────────────

function PartialWarning({ warning, dataPoints }) {
  return (
    <div className="flex items-start gap-3 px-4 py-3 rounded-xl bg-amber-50 border border-amber-200">
      <svg viewBox="0 0 20 20" fill="currentColor" className="w-5 h-5 text-amber-500 shrink-0 mt-0.5">
        <path fillRule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clipRule="evenodd" />
      </svg>
      <div>
        <p className="text-sm font-medium text-amber-800">Limited data — partial analysis</p>
        <p className="text-xs text-amber-700 mt-0.5">
          {warning ?? `Only ${dataPoints} data point${dataPoints !== 1 ? 's' : ''} available. Scrape more data for reliable forecasts.`}
        </p>
      </div>
    </div>
  )
}

// ── Recommendation panel ──────────────────────────────────────────────────────

function RecommendationPanel({ analytics }) {
  const rec = analytics.recommendation
  const config = {
    lower: { bg: 'bg-rose-50',    border: 'border-rose-200',    text: 'text-rose-800',    sub: 'text-rose-600',    icon: '↓', title: 'Consider Lowering Your Price' },
    raise: { bg: 'bg-emerald-50', border: 'border-emerald-200', text: 'text-emerald-800', sub: 'text-emerald-600', icon: '↑', title: 'Opportunity to Raise Your Price' },
    hold:  { bg: 'bg-amber-50',   border: 'border-amber-200',   text: 'text-amber-800',   sub: 'text-amber-600',   icon: '→', title: 'Hold Your Current Price' },
  }[rec] ?? { bg: 'bg-slate-50', border: 'border-slate-200', text: 'text-slate-800', sub: 'text-slate-500', icon: '—', title: 'No Recommendation' }

  return (
    <div className={`rounded-2xl border p-5 ${config.bg} ${config.border}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs font-medium text-slate-500 uppercase tracking-wide mb-1">AI Recommendation</p>
          <p className={`text-lg font-display font-bold ${config.text}`}>
            {config.icon} {config.title}
          </p>
        </div>
        {analytics.suggested_price != null && (
          <div className="text-right shrink-0">
            <p className="text-xs text-slate-400">Suggested price</p>
            <p className={`text-xl font-display font-bold ${config.text}`}>
              {fmt(analytics.suggested_price)}
            </p>
          </div>
        )}
      </div>
    </div>
  )
}

// ── Price History Chart ───────────────────────────────────────────────────────

function PriceChart({ logs }) {
  if (!logs || logs.length === 0) {
    return (
      <div className="flex items-center justify-center h-48 text-slate-400 text-sm">
        No price history yet — trigger a scrape to start collecting data.
      </div>
    )
  }

  // Sort oldest → newest
  const sorted = [...logs].sort((a, b) => new Date(a.scraped_at) - new Date(b.scraped_at))

  const labels = sorted.map(l =>
    new Date(l.scraped_at).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
  )
  const prices = sorted.map(l => l.price)

  const data = {
    labels,
    datasets: [
      {
        label: 'Price',
        data: prices,
        borderColor: '#4f46e5',
        backgroundColor: 'rgba(79, 70, 229, 0.07)',
        borderWidth: 2,
        pointRadius: prices.length > 30 ? 0 : 3,
        pointHoverRadius: 5,
        pointBackgroundColor: '#4f46e5',
        fill: true,
        tension: 0.3,
      },
    ],
  }

  const options = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: 'index', intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: '#1e293b',
        titleColor: '#94a3b8',
        bodyColor: '#f8fafc',
        padding: 10,
        cornerRadius: 8,
        callbacks: {
          label: ctx => fmt(ctx.parsed.y),
        },
      },
    },
    scales: {
      x: {
        grid: { display: false },
        ticks: { color: '#94a3b8', font: { size: 11 }, maxTicksLimit: 8 },
      },
      y: {
        grid: { color: '#f1f5f9' },
        ticks: {
          color: '#94a3b8',
          font: { size: 11 },
          callback: v => fmt(v),
        },
      },
    },
  }

  return (
    <div style={{ height: '260px' }}>
      <Line data={data} options={options} />
    </div>
  )
}

// ── Controls strip ────────────────────────────────────────────────────────────

const WINDOW_OPTIONS   = [7, 14, 30, 60, 90, 180, 365]
const FORECAST_OPTIONS = [3, 7, 14, 30, 60, 90]

function AnalyticsControls({ windowDays, forecastDays, onChange }) {
  return (
    <div className="flex items-center gap-4 flex-wrap">
      <div className="flex items-center gap-2">
        <label className="text-xs font-medium text-slate-500">Window</label>
        <select
          className="input py-1.5 w-28 text-xs"
          value={windowDays}
          onChange={e => onChange({ windowDays: Number(e.target.value), forecastDays })}
        >
          {WINDOW_OPTIONS.map(d => (
            <option key={d} value={d}>{d} days</option>
          ))}
        </select>
      </div>
      <div className="flex items-center gap-2">
        <label className="text-xs font-medium text-slate-500">Forecast</label>
        <select
          className="input py-1.5 w-28 text-xs"
          value={forecastDays}
          onChange={e => onChange({ windowDays, forecastDays: Number(e.target.value) })}
        >
          {FORECAST_OPTIONS.map(d => (
            <option key={d} value={d}>{d} days</option>
          ))}
        </select>
      </div>
    </div>
  )
}

// ── Competitor Detail ─────────────────────────────────────────────────────────

export default function CompetitorDetail() {
  const { id } = useParams()

  const [competitor, setCompetitor] = useState(null)
  const [analytics,  setAnalytics]  = useState(null)
  const [logs,       setLogs]       = useState([])
  const [loading,    setLoading]    = useState(true)
  const [aLoading,   setALoading]   = useState(false)
  const [error,      setError]      = useState(null)
  const [scraping,   setScraping]   = useState(false)
  const [scrapeMsg,  setScrapeMsg]  = useState(null)

  const [params, setParams] = useState({ windowDays: 30, forecastDays: 7 })

  // Initial load — competitor + logs + analytics
  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [comp, logsData, analyticsData] = await Promise.all([
        competitorsApi.get(id),
        priceLogsApi.list(id),
        analyticsApi.forCompetitor(id, params),
      ])
      setCompetitor(comp)
      setLogs(logsData)
      setAnalytics(analyticsData)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [id]) // eslint-disable-line

  useEffect(() => { load() }, [load])

  // Re-fetch analytics when params change (not on initial load)
  const isFirstRender = useRef(true)
  useEffect(() => {
    if (isFirstRender.current) { isFirstRender.current = false; return }
    setALoading(true)
    analyticsApi.forCompetitor(id, params)
      .then(setAnalytics)
      .catch(() => {})
      .finally(() => setALoading(false))
  }, [params, id])

  async function handleScrape() {
    setScraping(true)
    setScrapeMsg(null)
    try {
      const res = await scraperApi.trigger(id)
      setScrapeMsg({ ok: true, text: `Scraped £${res.price.toFixed(2)} successfully` })
      // Reload logs and analytics after scrape
      const [freshLogs, freshAnalytics] = await Promise.all([
        priceLogsApi.list(id),
        analyticsApi.forCompetitor(id, params),
      ])
      setLogs(freshLogs)
      setAnalytics(freshAnalytics)
    } catch (err) {
      setScrapeMsg({ ok: false, text: err.message })
    } finally {
      setScraping(false)
      setTimeout(() => setScrapeMsg(null), 5000)
    }
  }

  if (loading) return (
    <div className="flex items-center justify-center py-24"><Spinner size="lg" /></div>
  )
  if (error) return (
    <div className="card p-8 text-center">
      <p className="text-rose-600 text-sm">{error}</p>
      <button className="btn-secondary mt-4" onClick={load}>Retry</button>
    </div>
  )
  if (!competitor) return null

  return (
    <div className="animate-fade-in space-y-6">
      {/* ── Breadcrumb ──────────────────────────── */}
      <nav className="flex items-center gap-1.5 text-sm text-slate-400 flex-wrap">
        <Link to="/" className="hover:text-indigo-600 transition-colors">Dashboard</Link>
        <span>/</span>
        {competitor.product_id && (
          <>
            <Link to={`/products/${competitor.product_id}`} className="hover:text-indigo-600 transition-colors">
              Product
            </Link>
            <span>/</span>
          </>
        )}
        <span className="text-slate-700 font-medium truncate">
          {competitor.name || competitor.site_key}
        </span>
      </nav>

      {/* ── Competitor header card ───────────────── */}
      <div className="card p-6">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 mb-1">
              <div className="w-7 h-7 rounded-lg bg-indigo-100 flex items-center justify-center text-xs font-bold text-indigo-700 uppercase shrink-0">
                {competitor.site_key?.slice(0, 2)}
              </div>
              <h1 className="page-title truncate">
                {competitor.name || competitor.site_key}
              </h1>
            </div>
            <a
              href={competitor.url}
              target="_blank"
              rel="noreferrer"
              className="text-xs text-indigo-500 hover:underline truncate block"
              onClick={e => e.stopPropagation()}
            >
              {competitor.url}
            </a>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {scrapeMsg && (
              <span className={`text-sm ${scrapeMsg.ok ? 'text-emerald-600' : 'text-rose-500'}`}>
                {scrapeMsg.text}
              </span>
            )}
            <button className="btn-primary" onClick={handleScrape} disabled={scraping}>
              {scraping ? <Spinner size="sm" /> : (
                <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
                  <path fillRule="evenodd" d="M4 2a1 1 0 011 1v2.101a7.002 7.002 0 0111.601 2.566 1 1 0 11-1.885.666A5.002 5.002 0 005.999 7H9a1 1 0 010 2H4a1 1 0 01-1-1V3a1 1 0 011-1zm.008 9.057a1 1 0 011.276.61A5.002 5.002 0 0014.001 13H11a1 1 0 110-2h5a1 1 0 011 1v5a1 1 0 11-2 0v-2.101a7.002 7.002 0 01-11.601-2.566 1 1 0 01.61-1.276z" clipRule="evenodd" />
                </svg>
              )}
              {scraping ? 'Scraping…' : 'Scrape now'}
            </button>
          </div>
        </div>

        {/* Quick stats */}
        <div className="flex items-center gap-6 mt-4 pt-4 border-t border-slate-100 flex-wrap text-sm">
          <div>
            <span className="text-slate-400">Last price  </span>
            <span className="font-display font-bold text-slate-900">{fmt(competitor.last_price)}</span>
          </div>
          <div>
            <span className="text-slate-400">Last scraped  </span>
            <span className="text-slate-700">{timeAgo(competitor.last_scraped_at)}</span>
          </div>
          <div>
            <span className="text-slate-400">Data points  </span>
            <span className="text-slate-700">{logs.length}</span>
          </div>
          <div>
            <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${competitor.is_active ? 'bg-emerald-50 text-emerald-600 border border-emerald-200' : 'bg-slate-100 text-slate-500'}`}>
              {competitor.is_active ? 'Active' : 'Inactive'}
            </span>
          </div>
        </div>
      </div>

      {/* ── Analytics controls ───────────────────── */}
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <h2 className="section-title">Analytics</h2>
        <AnalyticsControls
          windowDays={params.windowDays}
          forecastDays={params.forecastDays}
          onChange={setParams}
        />
      </div>

      {/* ── Partial warning ──────────────────────── */}
      {analytics?.partial && (
        <PartialWarning warning={analytics.warning} dataPoints={analytics.data_points_used} />
      )}

      {/* ── Stat tiles ───────────────────────────── */}
      {aLoading ? (
        <div className="flex items-center gap-2 text-slate-400 text-sm py-4">
          <Spinner size="sm" /> Updating analytics…
        </div>
      ) : analytics ? (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <StatTile
            label="Trend"
            value={
              { rising: '↑ Rising', falling: '↓ Falling', stable: '→ Stable' }[analytics.trend_direction] ?? '—'
            }
            sub={analytics.trend_slope != null ? `Slope: ${analytics.trend_slope.toFixed(2)}` : null}
          />
          <StatTile
            label="Volatility"
            value={analytics.volatility_score != null ? `${(analytics.volatility_score * 100).toFixed(1)}%` : '—'}
            sub="Price variability"
          />
          <StatTile
            label={`${params.forecastDays}d Forecast`}
            value={fmt(analytics.forecasted_price)}
            sub={`Based on ${analytics.data_points_used} data points`}
            accent
          />
          <StatTile
            label="Suggested price"
            value={fmt(analytics.suggested_price)}
            sub={`Recommendation: ${analytics.recommendation ?? '—'}`}
            accent
          />
        </div>
      ) : null}

      {/* ── Recommendation ───────────────────────── */}
      {analytics && !analytics.partial && analytics.recommendation && (
        <RecommendationPanel analytics={analytics} />
      )}

      {/* ── Price history chart ──────────────────── */}
      <div className="card p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="section-title">Price history</h2>
          <span className="text-xs text-slate-400">{logs.length} data point{logs.length !== 1 ? 's' : ''}</span>
        </div>
        <PriceChart logs={logs} />
      </div>

      {/* ── Raw log table (last 20) ──────────────── */}
      {logs.length > 0 && (
        <div className="card">
          <div className="px-6 py-4 border-b border-slate-100">
            <h2 className="section-title">Recent price logs</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-100">
                  <th className="text-left px-6 py-3 text-xs font-medium text-slate-400 uppercase tracking-wide">Date &amp; time</th>
                  <th className="text-right px-6 py-3 text-xs font-medium text-slate-400 uppercase tracking-wide">Price</th>
                  <th className="text-right px-6 py-3 text-xs font-medium text-slate-400 uppercase tracking-wide">Currency</th>
                </tr>
              </thead>
              <tbody>
                {[...logs]
                  .sort((a, b) => new Date(b.scraped_at) - new Date(a.scraped_at))
                  .slice(0, 20)
                  .map(l => (
                    <tr key={l.id} className="border-b border-slate-50 hover:bg-slate-50/50 transition-colors">
                      <td className="px-6 py-3 text-slate-600">{fmtDate(l.scraped_at)}</td>
                      <td className="px-6 py-3 text-right font-display font-semibold text-slate-900">
                        {fmt(l.price, l.currency)}
                      </td>
                      <td className="px-6 py-3 text-right text-slate-400">{l.currency}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
