import { useState, useEffect, useCallback } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { productsApi } from '../api/products'
import { competitorsApi } from '../api/competitors'
import { analyticsApi } from '../api/analytics'
import { scraperApi } from '../api/scraper'
import { suggestedPriceApi } from '../api/sites'
import Spinner from '../components/Spinner'
import Modal from '../components/Modal'

// ── Helpers ───────────────────────────────────────────────────────────────────

function fmt(price, currency = 'GBP') {
  if (price == null) return '—'
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency, maximumFractionDigits: 2 })
    .format(price)
}

function timeAgo(dateStr) {
  if (!dateStr) return 'Never'
  const diff = (Date.now() - new Date(dateStr).getTime()) / 1000
  if (diff < 60)   return 'Just now'
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return `${Math.floor(diff / 86400)}d ago`
}

const TREND_MAP = {
  rising:  { cls: 'badge-rising',  label: '↑ Rising' },
  falling: { cls: 'badge-falling', label: '↓ Falling' },
  stable:  { cls: 'badge-stable',  label: '→ Stable' },
}
const REC_MAP = {
  lower: { cls: 'badge-lower', label: '↓ Lower' },
  raise: { cls: 'badge-raise', label: '↑ Raise' },
  hold:  { cls: 'badge-hold',  label: '→ Hold' },
}

// ── AI Suggested Price Panel ──────────────────────────────────────────────────

function SuggestedPricePanel({ productId, ourPrice }) {
  const [data,    setData]    = useState(null)
  const [loading, setLoading] = useState(true)
  const [error,   setError]   = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const result = await suggestedPriceApi.get(productId)
      setData(result)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [productId])

  useEffect(() => { load() }, [load])

  if (loading) return (
    <div className="card p-5 flex items-center gap-3">
      <Spinner size="sm" />
      <span className="text-sm text-slate-400">Loading AI pricing analysis…</span>
    </div>
  )

  if (error) return (
    <div className="card p-5 flex items-center justify-between gap-3">
      <span className="text-sm text-slate-400">AI pricing unavailable: {error}</span>
      <button className="btn-secondary text-xs py-1" onClick={load}>Retry</button>
    </div>
  )

  if (!data) return null

  // Determine action colour based on suggestion vs our price
  const noData    = data.competitor_count === 0 || data.suggested_price == null
  const hasSuggestion = data.suggested_price != null && data.suggested_price !== ourPrice
  const isRaise   = data.suggested_price > ourPrice
  const isLower   = data.suggested_price < ourPrice

  const accentClass = noData
    ? 'border-slate-200 bg-slate-50'
    : isRaise
    ? 'border-emerald-200 bg-emerald-50'
    : isLower
    ? 'border-amber-200 bg-amber-50'
    : 'border-blue-200 bg-blue-50'

  const priceClass = noData
    ? 'text-slate-400'
    : isRaise
    ? 'text-emerald-600'
    : isLower
    ? 'text-amber-600'
    : 'text-blue-600'

  const trendLabel = data.dominant_trend
    ? { rising: '↑ Rising market', falling: '↓ Falling market', stable: '→ Stable market' }[data.dominant_trend]
    : null

  return (
    <div className={`card p-5 border-2 ${accentClass}`}>
      <div className="flex items-start justify-between gap-4 flex-wrap">
        {/* Left — suggestion */}
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <svg viewBox="0 0 20 20" fill="currentColor" className={`w-4 h-4 shrink-0 ${priceClass}`}>
              <path fillRule="evenodd" d="M11.3 1.046A1 1 0 0112 2v5h4a1 1 0 01.82 1.573l-7 10A1 1 0 018 18v-5H4a1 1 0 01-.82-1.573l7-10a1 1 0 011.12-.38z" clipRule="evenodd" />
            </svg>
            <span className="text-xs font-semibold text-slate-500 uppercase tracking-wide">AI Suggested Price</span>
            {trendLabel && (
              <span className="text-xs text-slate-400 bg-white rounded-full px-2 py-0.5 border border-slate-200">
                {trendLabel}
              </span>
            )}
          </div>

          <div className="flex items-baseline gap-2 mt-1">
            <span className={`text-2xl font-display font-bold ${priceClass}`}>
              {noData ? '—' : fmt(data.suggested_price)}
            </span>
            {!noData && hasSuggestion && (
              <span className="text-sm text-slate-400">
                {isRaise ? '▲' : '▼'}
                {' '}{fmt(Math.abs(data.suggested_price - ourPrice))} from current
              </span>
            )}
            {!noData && !hasSuggestion && (
              <span className="text-sm text-slate-400">No change needed</span>
            )}
          </div>

          <p className="text-xs text-slate-500 mt-1.5 leading-relaxed">
            {data.suggestion_basis}
          </p>
        </div>

        {/* Right — market stats */}
        {data.competitor_count > 0 && (
          <div className="grid grid-cols-3 gap-3 shrink-0">
            <Stat label="Market floor" value={fmt(data.market_floor)} />
            <Stat label="Market avg" value={fmt(data.market_avg)} />
            <Stat label="Competitors" value={data.competitor_count} />
          </div>
        )}
      </div>

      {/* Per-competitor breakdown */}
      {data.competitors && data.competitors.length > 0 && (
        <div className="mt-4 pt-3 border-t border-white/60">
          <p className="text-xs font-medium text-slate-500 mb-2">Competitor breakdown</p>
          <div className="space-y-1.5">
            {data.competitors.map(c => (
              <div key={c.competitor_id} className="flex items-center justify-between gap-3 text-xs">
                <a
                  href={c.competitor_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-slate-600 hover:text-indigo-600 hover:underline truncate max-w-[280px]"
                >
                  {c.competitor_name || c.competitor_url}
                </a>
                <div className="flex items-center gap-2 shrink-0">
                  {c.forecasted_price != null
                    ? <span className="text-slate-700 font-medium">{fmt(c.forecasted_price)} <span className="text-slate-400 font-normal">(forecast)</span></span>
                    : c.last_known_price != null
                    ? <span className="text-slate-500">{fmt(c.last_known_price)} <span className="text-slate-400">(last known)</span></span>
                    : <span className="text-slate-300">No data</span>
                  }
                  {c.trend_direction && (
                    <span className={TREND_MAP[c.trend_direction]?.cls + ' badge'}>
                      {TREND_MAP[c.trend_direction]?.label}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="mt-3 flex justify-end">
        <button className="text-xs text-slate-400 hover:text-slate-600" onClick={load}>
          ↺ Refresh
        </button>
      </div>
    </div>
  )
}

function Stat({ label, value }) {
  return (
    <div className="text-center bg-white/70 rounded-xl px-3 py-2 border border-white">
      <p className="text-xs text-slate-400">{label}</p>
      <p className="text-sm font-display font-bold text-slate-700 mt-0.5">{value ?? '—'}</p>
    </div>
  )
}

// ── Edit product modal ────────────────────────────────────────────────────────

function EditProductModal({ product, onClose, onSaved }) {
  const [form,    setForm]    = useState({
    name:      product.name      ?? '',
    sku:       product.sku       ?? '',
    our_price: product.our_price ?? '',
  })
  const [error,   setError]   = useState(null)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const saved = await productsApi.update(product.id, {
        name:      form.name.trim(),
        sku:       form.sku.trim() || null,
        our_price: parseFloat(form.our_price),
      })
      onSaved(saved)
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal title="Edit product" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className="input-label">Product name *</label>
          <input type="text" required autoFocus className="input"
            value={form.name} onChange={e => setForm(f => ({ ...f, name: e.target.value }))} />
        </div>
        <div>
          <label className="input-label">SKU / Model number</label>
          <input type="text" className="input" placeholder="Optional"
            value={form.sku} onChange={e => setForm(f => ({ ...f, sku: e.target.value }))} />
        </div>
        <div>
          <label className="input-label">Our price (£) *</label>
          <input type="number" required min="0" step="0.01" className="input"
            value={form.our_price} onChange={e => setForm(f => ({ ...f, our_price: e.target.value }))} />
        </div>
        {error && <p className="text-rose-600 text-sm bg-rose-50 border border-rose-200 rounded-xl px-3 py-2">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" disabled={loading}>
            {loading ? <Spinner size="sm" /> : null}
            {loading ? 'Saving…' : 'Save changes'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// ── Add competitor modal ──────────────────────────────────────────────────────

const SITE_KEYS = ['amazon', 'flipkart', 'custom']

function AddCompetitorModal({ productId, onClose, onCreated }) {
  const [form, setForm] = useState({
    name: '', url: '', site_key: 'amazon', price_hint: '',
  })
  const [error,     setError]     = useState(null)
  const [loading,   setLoading]   = useState(false)
  const [discovering, setDiscovering] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setError(null)

    if (form.site_key === 'custom' && !form.price_hint.trim()) {
      setError('Please enter the current price shown on the page.')
      return
    }

    setLoading(true)
    if (form.site_key === 'custom') setDiscovering(true)

    try {
      const payload = {
        product_id: productId,
        name:       form.name.trim() || null,
        url:        form.url.trim(),
        site_key:   form.site_key,
      }
      if (form.site_key === 'custom') {
        payload.price_hint = form.price_hint.trim()
      }
      const comp = await competitorsApi.create(payload)
      onCreated(comp)
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
      setDiscovering(false)
    }
  }

  return (
    <Modal title="Add competitor" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className="input-label">Display name</label>
          <input type="text" className="input" placeholder="Optional"
            value={form.name} onChange={e => setForm(f => ({ ...f, name: e.target.value }))} />
        </div>
        <div>
          <label className="input-label">Product URL *</label>
          <input type="url" required autoFocus className="input"
            placeholder="https://www.amazon.in/dp/…"
            value={form.url} onChange={e => setForm(f => ({ ...f, url: e.target.value }))} />
        </div>
        <div>
          <label className="input-label">Site *</label>
          <select className="input bg-white" value={form.site_key}
            onChange={e => setForm(f => ({ ...f, site_key: e.target.value, price_hint: '' }))}>
            {SITE_KEYS.map(k => (
              <option key={k} value={k}>{k.charAt(0).toUpperCase() + k.slice(1)}</option>
            ))}
          </select>
        </div>

        {form.site_key === 'custom' && (
          <div>
            <label className="input-label">Current price on this page *</label>
            <input
              type="text"
              className="input"
              placeholder="e.g. 6999 or 6,999"
              value={form.price_hint}
              onChange={e => setForm(f => ({ ...f, price_hint: e.target.value }))}
            />
            <p className="text-xs text-slate-400 mt-1">
              Open the page, find the price, and type it here exactly as shown.
              We'll locate the right element automatically.
            </p>
          </div>
        )}

        {discovering && (
          <div className="flex items-center gap-2 text-sm text-indigo-600 bg-indigo-50 border border-indigo-100 rounded-xl px-3 py-2">
            <Spinner size="sm" />
            <span>Locating price element on page… this may take a minute.</span>
          </div>
        )}

        {error && (
          <p className="text-rose-600 text-sm bg-rose-50 border border-rose-200 rounded-xl px-3 py-2">
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2 pt-1">
          <button type="button" className="btn-secondary" onClick={onClose} disabled={loading}>
            Cancel
          </button>
          <button type="submit" className="btn-primary" disabled={loading}>
            {loading ? <Spinner size="sm" /> : null}
            {loading && form.site_key !== 'custom' ? 'Adding…' : null}
            {loading && form.site_key === 'custom' ? 'Discovering…' : null}
            {!loading ? 'Add competitor' : null}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// ── Competitor row ────────────────────────────────────────────────────────────

function CompetitorRow({ competitor, onNavigate, onDeleted }) {
  const [scraping, setScraping] = useState(false)
  const [localComp, setLocalComp] = useState(competitor)

  const analytics = localComp._analytics || {}
  const trend = analytics.trend_direction
  const rec   = analytics.recommendation

  async function handleScrape(e) {
    e.stopPropagation()
    setScraping(true)
    try {
      const result = await scraperApi.trigger(localComp.id)
      setLocalComp(prev => ({ ...prev, last_price: result.price, last_scraped_at: new Date().toISOString() }))
    } catch (err) {
      alert(err.message)
    } finally {
      setScraping(false)
    }
  }

  async function handleDelete(e) {
    e.stopPropagation()
    if (!window.confirm(`Remove "${localComp.name || localComp.url}" as a competitor?`)) return
    try {
      await competitorsApi.remove(localComp.id)
      onDeleted(localComp.id)
    } catch (err) {
      alert(err.message)
    }
  }

  return (
    <div
      className="flex items-center gap-4 px-4 py-3 rounded-xl hover:bg-slate-50 cursor-pointer group transition-colors"
      onClick={() => onNavigate(localComp.id)}
    >
      {/* Name + URL */}
      <div className="flex-1 min-w-0">
        <p className="text-sm font-medium text-slate-700 truncate">
          {localComp.name || new URL(localComp.url).hostname}
        </p>
        <p className="text-xs text-slate-400 truncate">{localComp.url}</p>
      </div>

      {/* Last price */}
      <div className="text-right shrink-0">
        <p className="font-display font-semibold text-slate-900 text-sm">
          {fmt(localComp.last_price)}
        </p>
        <p className="text-xs text-slate-400">{timeAgo(localComp.last_scraped_at)}</p>
      </div>

      {/* Badges */}
      <div className="flex items-center gap-1.5 shrink-0">
        {trend && <span className={TREND_MAP[trend]?.cls + ' badge'}>{TREND_MAP[trend]?.label}</span>}
        {rec   && <span className={REC_MAP[rec]?.cls   + ' badge'}>{REC_MAP[rec]?.label}</span>}
      </div>

      {/* Actions */}
      <div className="flex items-center gap-1 shrink-0 opacity-0 group-hover:opacity-100 transition-opacity">
        <button
          onClick={handleScrape}
          disabled={scraping}
          title="Scrape now"
          className="p-1.5 rounded-lg text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 transition-colors"
        >
          {scraping
            ? <Spinner size="sm" />
            : (
              <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
                <path fillRule="evenodd" d="M4 2a1 1 0 011 1v2.101a7.002 7.002 0 0111.601 2.566 1 1 0 11-1.885.666A5.002 5.002 0 005.999 7H9a1 1 0 010 2H4a1 1 0 01-1-1V3a1 1 0 011-1zm.008 9.057a1 1 0 011.276.61A5.002 5.002 0 0014.001 13H11a1 1 0 110-2h5a1 1 0 011 1v5a1 1 0 11-2 0v-2.101a7.002 7.002 0 01-11.601-2.566 1 1 0 01.61-1.276z" clipRule="evenodd" />
              </svg>
            )
          }
        </button>
        <button
          onClick={handleDelete}
          title="Remove competitor"
          className="p-1.5 rounded-lg text-slate-400 hover:text-rose-500 hover:bg-rose-50 transition-colors"
        >
          <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
            <path fillRule="evenodd" d="M9 2a1 1 0 00-.894.553L7.382 4H4a1 1 0 000 2v10a2 2 0 002 2h8a2 2 0 002-2V6a1 1 0 100-2h-3.382l-.724-1.447A1 1 0 0011 2H9zM7 8a1 1 0 012 0v6a1 1 0 11-2 0V8zm5-1a1 1 0 00-1 1v6a1 1 0 102 0V8a1 1 0 00-1-1z" clipRule="evenodd" />
          </svg>
        </button>
      </div>
    </div>
  )
}

// ── Product Detail ────────────────────────────────────────────────────────────

export default function ProductDetail() {
  const { id }       = useParams()
  const navigate     = useNavigate()

  const [product,     setProduct]     = useState(null)
  const [competitors, setCompetitors] = useState([])
  const [loading,     setLoading]     = useState(true)
  const [error,       setError]       = useState(null)
  const [showEdit,    setShowEdit]    = useState(false)
  const [showAddComp, setShowAddComp] = useState(false)
  const [deleting,    setDeleting]    = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [prod, comps] = await Promise.all([
        productsApi.get(id),
        competitorsApi.listByProduct(id),
      ])
      setProduct(prod)
      setCompetitors(comps)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => { load() }, [load])

  async function handleDeleteProduct() {
    if (!window.confirm(`Delete "${product.name}" and all its competitors? This cannot be undone.`)) return
    setDeleting(true)
    try {
      await productsApi.remove(id)
      navigate('/')
    } catch (err) {
      alert(err.message)
      setDeleting(false)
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
  if (!product) return null

  return (
    <div className="animate-fade-in space-y-6">
      {/* ── Breadcrumb ──────────────────────────── */}
      <nav className="flex items-center gap-1.5 text-sm text-slate-400">
        <Link to="/" className="hover:text-indigo-600 transition-colors">Dashboard</Link>
        <span>/</span>
        <span className="text-slate-700 font-medium truncate">{product.name}</span>
      </nav>

      {/* ── Product header card ──────────────────── */}
      <div className="card p-6">
        <div className="flex items-start justify-between gap-4">
          <div className="flex-1 min-w-0">
            <h1 className="page-title truncate">{product.name}</h1>
            {product.sku && (
              <p className="text-sm text-slate-400 mt-0.5">SKU: {product.sku}</p>
            )}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button className="btn-secondary" onClick={() => setShowEdit(true)}>
              <svg viewBox="0 0 20 20" fill="currentColor" className="w-3.5 h-3.5">
                <path d="M13.586 3.586a2 2 0 112.828 2.828l-.793.793-2.828-2.828.793-.793zM11.379 5.793L3 14.172V17h2.828l8.38-8.379-2.83-2.828z" />
              </svg>
              Edit
            </button>
            <button className="btn-danger" onClick={handleDeleteProduct} disabled={deleting}>
              {deleting ? <Spinner size="sm" /> : (
                <svg viewBox="0 0 20 20" fill="currentColor" className="w-3.5 h-3.5">
                  <path fillRule="evenodd" d="M9 2a1 1 0 00-.894.553L7.382 4H4a1 1 0 000 2v10a2 2 0 002 2h8a2 2 0 002-2V6a1 1 0 100-2h-3.382l-.724-1.447A1 1 0 0011 2H9zM7 8a1 1 0 012 0v6a1 1 0 11-2 0V8zm5-1a1 1 0 00-1 1v6a1 1 0 102 0V8a1 1 0 00-1-1z" clipRule="evenodd" />
                </svg>
              )}
              Delete
            </button>
          </div>
        </div>

        <div className="flex items-baseline gap-2 mt-4 pt-4 border-t border-slate-100">
          <span className="text-3xl font-display font-bold text-slate-900">
            {fmt(product.our_price)}
          </span>
          <span className="text-sm text-slate-400 font-medium">our current price</span>
        </div>
      </div>

      {/* ── AI Suggested Price ────────────────────── */}
      <SuggestedPricePanel productId={Number(id)} ourPrice={product.our_price} />

      {/* ── Competitors ─────────────────────────── */}
      <div className="card">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-100">
          <div>
            <h2 className="section-title">Competitors</h2>
            <p className="text-xs text-slate-400 mt-0.5">Click a row to view price history & analytics</p>
          </div>
          <button className="btn-primary" onClick={() => setShowAddComp(true)}>
            <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
              <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
            </svg>
            Add competitor
          </button>
        </div>

        <div className="px-2 py-2">
          {competitors.length === 0 ? (
            <div className="py-10 text-center">
              <p className="text-slate-400 text-sm">No competitors tracked yet.</p>
              <button className="btn-secondary mt-3" onClick={() => setShowAddComp(true)}>
                Add your first competitor
              </button>
            </div>
          ) : (
            <div className="divide-y divide-slate-50">
              {competitors.map(c => (
                <CompetitorRow
                  key={c.id}
                  competitor={c}
                  onNavigate={cid => navigate(`/competitors/${cid}`)}
                  onDeleted={cid => setCompetitors(prev => prev.filter(x => x.id !== cid))}
                />
              ))}
            </div>
          )}
        </div>
      </div>

      {/* ── Modals ──────────────────────────────── */}
      {showEdit && (
        <EditProductModal
          product={product}
          onClose={() => setShowEdit(false)}
          onSaved={p => setProduct(p)}
        />
      )}
      {showAddComp && (
        <AddCompetitorModal
          productId={Number(id)}
          onClose={() => setShowAddComp(false)}
          onCreated={c => setCompetitors(prev => [...prev, c])}
        />
      )}
    </div>
  )
}
