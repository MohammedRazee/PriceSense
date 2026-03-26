import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { productsApi } from '../api/products'
import { competitorsApi } from '../api/competitors'
import { analyticsApi } from '../api/analytics'
import Spinner from '../components/Spinner'
import Modal from '../components/Modal'

// ── Helpers ──────────────────────────────────────────────────────────────────

function fmt(price, currency = 'GBP') {
  if (price == null) return '—'
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency, maximumFractionDigits: 2 })
    .format(price)
}

function RecommendationBadge({ rec }) {
  if (!rec) return null
  const map = {
    lower: { cls: 'badge-lower', label: 'Lower price', icon: '↓' },
    raise: { cls: 'badge-raise', label: 'Raise price', icon: '↑' },
    hold:  { cls: 'badge-hold',  label: 'Hold price',  icon: '→' },
  }
  const { cls, label, icon } = map[rec] ?? map.hold
  return <span className={cls}>{icon} {label}</span>
}

function TrendBadge({ trend }) {
  if (!trend) return null
  const map = {
    rising:  { cls: 'badge-rising',  label: '↑ Rising' },
    falling: { cls: 'badge-falling', label: '↓ Falling' },
    stable:  { cls: 'badge-stable',  label: '→ Stable' },
  }
  const { cls, label } = map[trend] ?? map.stable
  return <span className={cls}>{label}</span>
}

// ── Product card ─────────────────────────────────────────────────────────────

function ProductCard({ product, onNavigate }) {
  const [competitors, setCompetitors] = useState([])
  const [analytics,   setAnalytics]   = useState([])  // array of analytics results
  const [loading,     setLoading]     = useState(true)

  useEffect(() => {
    let cancelled = false
    async function load() {
      try {
        const comps = await competitorsApi.listByProduct(product.id)
        if (cancelled) return
        setCompetitors(comps)

        // Fetch analytics for each competitor in parallel
        const results = await Promise.allSettled(
          comps.map(c => analyticsApi.forCompetitor(c.id))
        )
        if (cancelled) return
        setAnalytics(results.map(r => r.status === 'fulfilled' ? r.value : null))
      } catch (_) {
        // non-fatal
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    load()
    return () => { cancelled = true }
  }, [product.id])

  // Summarise recommendations across all competitors
  const recCounts = analytics.reduce((acc, a) => {
    if (a?.recommendation) acc[a.recommendation] = (acc[a.recommendation] || 0) + 1
    return acc
  }, {})

  const dominantRec = ['lower', 'raise', 'hold'].find(k => recCounts[k] > 0) ?? null

  return (
    <div
      className="card-hover p-5 flex flex-col gap-4 animate-slide-up"
      onClick={() => onNavigate(product.id)}
    >
      {/* Header */}
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <h3 className="font-display font-semibold text-slate-900 text-base truncate">
            {product.name}
          </h3>
          {product.sku && (
            <p className="text-xs text-slate-400 mt-0.5">SKU: {product.sku}</p>
          )}
        </div>
        {dominantRec && <RecommendationBadge rec={dominantRec} />}
      </div>

      {/* Our price */}
      <div className="flex items-baseline gap-1.5">
        <span className="text-2xl font-display font-bold text-slate-900">
          {fmt(product.our_price)}
        </span>
        <span className="text-xs text-slate-400 font-medium">our price</span>
      </div>

      {/* Competitors summary */}
      <div className="border-t border-slate-100 pt-4">
        {loading ? (
          <div className="flex items-center gap-2 text-slate-400 text-sm">
            <Spinner size="sm" /> Loading competitors…
          </div>
        ) : competitors.length === 0 ? (
          <p className="text-slate-400 text-sm">No competitors tracked yet</p>
        ) : (
          <div className="space-y-2">
            {competitors.slice(0, 3).map((c, i) => {
              const a = analytics[i]
              return (
                <div key={c.id} className="flex items-center justify-between text-sm">
                  <span className="text-slate-600 truncate max-w-[140px]">{c.name || c.site_key}</span>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="font-medium text-slate-800">
                      {fmt(c.last_price)}
                    </span>
                    {a && !a.partial && <TrendBadge trend={a.trend_direction} />}
                  </div>
                </div>
              )
            })}
            {competitors.length > 3 && (
              <p className="text-xs text-slate-400">+{competitors.length - 3} more</p>
            )}
          </div>
        )}
      </div>

      {/* Footer */}
      <div className="flex items-center justify-between text-xs text-slate-400 border-t border-slate-100 pt-3">
        <span>{competitors.length} competitor{competitors.length !== 1 ? 's' : ''}</span>
        <span className="text-indigo-500 font-medium">View details →</span>
      </div>
    </div>
  )
}

// ── Add Product modal ─────────────────────────────────────────────────────────

function AddProductModal({ onClose, onCreated }) {
  const [form,    setForm]    = useState({ name: '', sku: '', our_price: '' })
  const [error,   setError]   = useState(null)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const payload = {
        name:      form.name.trim(),
        sku:       form.sku.trim() || null,
        our_price: parseFloat(form.our_price),
      }
      const product = await productsApi.create(payload)
      onCreated(product)
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal title="Add product" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className="input-label">Product name *</label>
          <input
            type="text"
            required
            autoFocus
            className="input"
            placeholder="e.g. Samsung Galaxy S24"
            value={form.name}
            onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
          />
        </div>
        <div>
          <label className="input-label">SKU / Model number</label>
          <input
            type="text"
            className="input"
            placeholder="Optional"
            value={form.sku}
            onChange={e => setForm(f => ({ ...f, sku: e.target.value }))}
          />
        </div>
        <div>
          <label className="input-label">Our price (£) *</label>
          <input
            type="number"
            required
            min="0"
            step="0.01"
            className="input"
            placeholder="e.g. 299.99"
            value={form.our_price}
            onChange={e => setForm(f => ({ ...f, our_price: e.target.value }))}
          />
        </div>

        {error && (
          <p className="text-rose-600 text-sm bg-rose-50 border border-rose-200 rounded-xl px-3 py-2">
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2 pt-1">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" disabled={loading}>
            {loading ? <Spinner size="sm" /> : null}
            {loading ? 'Saving…' : 'Add product'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// ── Dashboard ─────────────────────────────────────────────────────────────────

export default function Dashboard() {
  const { user }    = useAuth()
  const navigate    = useNavigate()
  const [products,  setProducts]  = useState([])
  const [loading,   setLoading]   = useState(true)
  const [error,     setError]     = useState(null)
  const [showModal, setShowModal] = useState(false)

  const loadProducts = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await productsApi.list()
      setProducts(data)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { loadProducts() }, [loadProducts])

  const handleProductCreated = (p) => setProducts(prev => [p, ...prev])

  return (
    <div className="animate-fade-in">
      {/* ── Header ──────────────────────────────── */}
      <div className="flex items-start justify-between mb-8 gap-4">
        <div>
          <h1 className="page-title">
            {getGreeting()},{' '}
            <span className="text-indigo-600">{user?.email?.split('@')[0]}</span>
          </h1>
          <p className="text-slate-500 text-sm mt-1">
            {products.length > 0
              ? `Tracking ${products.length} product${products.length !== 1 ? 's' : ''} across your catalogue`
              : 'Add your first product to start tracking competitor prices'}
          </p>
        </div>
        <button className="btn-primary shrink-0" onClick={() => setShowModal(true)}>
          <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
            <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
          </svg>
          Add product
        </button>
      </div>

      {/* ── States ──────────────────────────────── */}
      {loading && (
        <div className="flex items-center justify-center py-24">
          <Spinner size="lg" />
        </div>
      )}

      {!loading && error && (
        <div className="card p-6 text-center">
          <p className="text-rose-600 text-sm">{error}</p>
          <button className="btn-secondary mt-4" onClick={loadProducts}>Retry</button>
        </div>
      )}

      {!loading && !error && products.length === 0 && (
        <div className="card p-12 flex flex-col items-center text-center gap-4">
          <div className="w-14 h-14 rounded-2xl bg-indigo-50 flex items-center justify-center">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" className="w-7 h-7 text-indigo-500">
              <path strokeLinecap="round" strokeLinejoin="round" d="M20.25 7.5l-.625 10.632a2.25 2.25 0 01-2.247 2.118H6.622a2.25 2.25 0 01-2.247-2.118L3.75 7.5M10 11.25h4M3.375 7.5h17.25c.621 0 1.125-.504 1.125-1.125v-1.5c0-.621-.504-1.125-1.125-1.125H3.375c-.621 0-1.125.504-1.125 1.125v1.5c0 .621.504 1.125 1.125 1.125z" />
            </svg>
          </div>
          <div>
            <h3 className="font-display font-semibold text-slate-900 text-lg">No products yet</h3>
            <p className="text-slate-500 text-sm mt-1 max-w-xs">
              Add your first product to start tracking competitor prices and getting repricing recommendations.
            </p>
          </div>
          <button className="btn-primary" onClick={() => setShowModal(true)}>
            <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
              <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
            </svg>
            Add your first product
          </button>
        </div>
      )}

      {/* ── Product grid ─────────────────────────── */}
      {!loading && !error && products.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {products.map((p, i) => (
            <div key={p.id} style={{ animationDelay: `${i * 60}ms` }}>
              <ProductCard
                product={p}
                onNavigate={id => navigate(`/products/${id}`)}
              />
            </div>
          ))}
        </div>
      )}

      {/* ── Modal ────────────────────────────────── */}
      {showModal && (
        <AddProductModal
          onClose={() => setShowModal(false)}
          onCreated={handleProductCreated}
        />
      )}
    </div>
  )
}

function getGreeting() {
  const h = new Date().getHours()
  if (h < 12) return 'Good morning'
  if (h < 17) return 'Good afternoon'
  return 'Good evening'
}
