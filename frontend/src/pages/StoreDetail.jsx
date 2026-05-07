import { useState, useEffect, useCallback } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { productsApi } from '../api/products'
import { competitorsApi } from '../api/competitors'
import { analyticsApi } from '../api/analytics'
import { sitesApi } from '../api/sites'
import Spinner from '../components/Spinner'
import Modal from '../components/Modal'

// ── Helpers ───────────────────────────────────────────────────────────────────

function fmt(price) {
  if (price == null) return '—'
  return new Intl.NumberFormat('en-GB', {
    style: 'currency', currency: 'GBP', maximumFractionDigits: 2,
  }).format(price)
}

function RecommendationBadge({ rec }) {
  if (!rec) return null
  const map = {
    lower: { cls: 'badge-lower', label: '↓ Lower' },
    raise: { cls: 'badge-raise', label: '↑ Raise' },
    hold:  { cls: 'badge-hold',  label: '→ Hold'  },
  }
  const { cls, label } = map[rec] ?? map.hold
  return <span className={cls}>{label}</span>
}

// ── Add Product Modal ─────────────────────────────────────────────────────────

function AddProductModal({ siteId, onClose, onCreated }) {
  const [form,    setForm]    = useState({ name: '', sku: '', our_price: '', category: '' })
  const [error,   setError]   = useState(null)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const product = await productsApi.create({
        name:      form.name.trim(),
        sku:       form.sku.trim() || null,
        our_price: parseFloat(form.our_price),
        site_id:   siteId,
        category:  form.category.trim() || null,
      })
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
            type="text" required autoFocus className="input"
            placeholder="e.g. Bathroom Headlight Pro"
            value={form.name}
            onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
          />
        </div>
        <div>
          <label className="input-label">SKU / Model number</label>
          <input
            type="text" className="input" placeholder="Optional"
            value={form.sku}
            onChange={e => setForm(f => ({ ...f, sku: e.target.value }))}
          />
        </div>
        <div>
          <label className="input-label">Your price (£) *</label>
          <input
            type="number" required min="0" step="0.01" className="input"
            placeholder="e.g. 135.00"
            value={form.our_price}
            onChange={e => setForm(f => ({ ...f, our_price: e.target.value }))}
          />
        </div>
        <div>
          <label className="input-label">
            Category{' '}
            <span className="text-slate-400 font-normal">(recommended)</span>
          </label>
          <input
            type="text" className="input"
            placeholder="e.g. Shower Trays, Water Softeners, Lighting"
            value={form.category}
            onChange={e => setForm(f => ({ ...f, category: e.target.value }))}
          />
          <p className="text-xs text-slate-400 mt-1">
            Groups products together so you can filter your catalogue easily.
          </p>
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

// ── Product Card ──────────────────────────────────────────────────────────────

function ProductCard({ product }) {
  const navigate = useNavigate()
  const [competitors, setCompetitors] = useState([])
  const [analytics,   setAnalytics]   = useState([])
  const [loading,     setLoading]     = useState(true)

  useEffect(() => {
    let cancelled = false
    async function load() {
      try {
        const comps = await competitorsApi.listByProduct(product.id)
        if (cancelled) return
        setCompetitors(comps)
        const results = await Promise.allSettled(
          comps.map(c => analyticsApi.forCompetitor(c.id))
        )
        if (cancelled) return
        setAnalytics(results.map(r => r.status === 'fulfilled' ? r.value : null))
      } catch (_) {}
      finally { if (!cancelled) setLoading(false) }
    }
    load()
    return () => { cancelled = true }
  }, [product.id])

  const recCounts = analytics.reduce((acc, a) => {
    if (a?.recommendation) acc[a.recommendation] = (acc[a.recommendation] || 0) + 1
    return acc
  }, {})
  const dominantRec = ['lower', 'raise', 'hold'].find(k => recCounts[k] > 0) ?? null

  return (
    <div
      className="card-hover p-5 flex flex-col gap-4 animate-slide-up cursor-pointer"
      onClick={() => navigate(`/products/${product.id}`)}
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

      {/* Tags / category */}
      {product.tags && product.tags.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {product.tags.slice(0, 3).map(tag => (
            <span key={tag.id} className="inline-block px-2 py-0.5 rounded-full text-xs bg-slate-100 text-slate-500 font-medium">
              {tag.name}
            </span>
          ))}
          {product.tags.length > 3 && (
            <span className="inline-block px-2 py-0.5 rounded-full text-xs bg-slate-100 text-slate-400">
              +{product.tags.length - 3}
            </span>
          )}
        </div>
      )}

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
            {competitors.slice(0, 3).map(c => (
              <div key={c.id} className="flex items-center justify-between text-sm">
                <span className="text-slate-500 truncate max-w-[140px]">{c.name}</span>
                <span className="font-medium text-slate-800 shrink-0">{fmt(c.last_price)}</span>
              </div>
            ))}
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

// ── Category filter bar ───────────────────────────────────────────────────────

function CategoryFilter({ tags, activeTag, onChange }) {
  if (tags.length === 0) return null
  return (
    <div className="flex items-center gap-2 flex-wrap">
      <button
        onClick={() => onChange(null)}
        className={`px-3 py-1.5 rounded-full text-xs font-medium transition-colors border ${
          activeTag === null
            ? 'bg-indigo-600 text-white border-indigo-600'
            : 'bg-white text-slate-600 border-slate-200 hover:border-indigo-300 hover:text-indigo-600'
        }`}
      >
        All
      </button>
      {tags.map(tag => (
        <button
          key={tag.id}
          onClick={() => onChange(tag.name)}
          className={`px-3 py-1.5 rounded-full text-xs font-medium transition-colors border ${
            activeTag === tag.name
              ? 'bg-indigo-600 text-white border-indigo-600'
              : 'bg-white text-slate-600 border-slate-200 hover:border-indigo-300 hover:text-indigo-600'
          }`}
        >
          {tag.name}
        </button>
      ))}
    </div>
  )
}

// ── Store Detail Page ─────────────────────────────────────────────────────────

export default function StoreDetail() {
  const { siteId }   = useParams()
  const navigate     = useNavigate()

  const [site,       setSite]       = useState(null)
  const [products,   setProducts]   = useState([])
  const [tags,       setTags]       = useState([])
  const [activeTag,  setActiveTag]  = useState(null)
  const [loading,    setLoading]    = useState(true)
  const [error,      setError]      = useState(null)
  const [showAdd,    setShowAdd]    = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [siteData, allProducts, allTags] = await Promise.all([
        sitesApi.get(siteId),
        productsApi.list(),
        productsApi.listTags(),
      ])
      setSite(siteData)
      setProducts(allProducts.filter(p => p.site_id === Number(siteId)))
      setTags(allTags)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [siteId])

  useEffect(() => { load() }, [load])

  // Filter products by active tag
  const filteredProducts = activeTag
    ? products.filter(p => p.tags?.some(t => t.name === activeTag))
    : products

  if (loading) return (
    <div className="flex items-center justify-center py-24"><Spinner size="lg" /></div>
  )
  if (error) return (
    <div className="card p-8 text-center">
      <p className="text-rose-600 text-sm">{error}</p>
      <button className="btn-secondary mt-4" onClick={load}>Retry</button>
    </div>
  )
  if (!site) return null

  return (
    <div className="animate-fade-in space-y-6">
      {/* ── Breadcrumb ───────────────────────────── */}
      <nav className="flex items-center gap-1.5 text-sm text-slate-400">
        <Link to="/" className="hover:text-indigo-600 transition-colors">Dashboard</Link>
        <span>/</span>
        <span className="text-slate-700 font-medium">{site.name}</span>
      </nav>

      {/* ── Header ───────────────────────────────── */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="page-title">{site.name}</h1>
          <p className="text-slate-400 text-sm mt-0.5">
            {products.length} product{products.length !== 1 ? 's' : ''} tracked
            {site.url && (
              <>
                {' · '}
                <a href={site.url} target="_blank" rel="noopener noreferrer"
                  className="text-indigo-400 hover:underline">
                  {site.url}
                </a>
              </>
            )}
          </p>
        </div>
        <button className="btn-primary shrink-0" onClick={() => setShowAdd(true)}>
          <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
            <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
          </svg>
          Add product
        </button>
      </div>

      {/* ── Category filter ───────────────────────── */}
      {tags.length > 0 && (
        <CategoryFilter
          tags={tags}
          activeTag={activeTag}
          onChange={setActiveTag}
        />
      )}

      {/* ── Empty state ───────────────────────────── */}
      {filteredProducts.length === 0 && (
        <div className="card p-12 flex flex-col items-center text-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-indigo-50 flex items-center justify-center">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" className="w-6 h-6 text-indigo-400">
              <path strokeLinecap="round" strokeLinejoin="round" d="M20.25 7.5l-.625 10.632a2.25 2.25 0 01-2.247 2.118H6.622a2.25 2.25 0 01-2.247-2.118L3.75 7.5M10 11.25h4M3.375 7.5h17.25c.621 0 1.125-.504 1.125-1.125v-1.5c0-.621-.504-1.125-1.125-1.125H3.375c-.621 0-1.125.504-1.125 1.125v1.5c0 .621.504 1.125 1.125 1.125z" />
            </svg>
          </div>
          <div>
            <h3 className="font-display font-semibold text-slate-900 text-lg">
              {activeTag ? `No products in "${activeTag}"` : 'No products yet'}
            </h3>
            <p className="text-slate-500 text-sm mt-1 max-w-xs">
              {activeTag
                ? 'Try a different category or clear the filter.'
                : 'Add your first product to start tracking competitor prices.'}
            </p>
          </div>
          {!activeTag && (
            <button className="btn-primary" onClick={() => setShowAdd(true)}>
              Add your first product
            </button>
          )}
          {activeTag && (
            <button className="btn-secondary" onClick={() => setActiveTag(null)}>
              Clear filter
            </button>
          )}
        </div>
      )}

      {/* ── Product grid ─────────────────────────── */}
      {filteredProducts.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {filteredProducts.map((p, i) => (
            <div key={p.id} style={{ animationDelay: `${i * 60}ms` }}>
              <ProductCard product={p} />
            </div>
          ))}
        </div>
      )}

      {/* ── Add product modal ─────────────────────── */}
      {showAdd && (
        <AddProductModal
          siteId={Number(siteId)}
          onClose={() => setShowAdd(false)}
          onCreated={p => {
            setProducts(prev => [p, ...prev])
            // Add new tag to filter bar if it's new
            if (p.tags?.length > 0) {
              setTags(prev => {
                const existing = new Set(prev.map(t => t.id))
                const newTags = p.tags.filter(t => !existing.has(t.id))
                return [...prev, ...newTags]
              })
            }
            setShowAdd(false)
          }}
        />
      )}
    </div>
  )
}
