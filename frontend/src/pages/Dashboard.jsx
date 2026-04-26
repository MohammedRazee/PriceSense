import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { productsApi } from '../api/products'
import { competitorsApi } from '../api/competitors'
import { analyticsApi } from '../api/analytics'
import { sitesApi } from '../api/sites'
import Spinner from '../components/Spinner'
import Modal from '../components/Modal'

// ── Helpers ──────────────────────────────────────────────────────────────────

function fmt(price, currency = 'GBP') {
  if (price == null) return '—'
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency, maximumFractionDigits: 2 })
    .format(price)
}

function getGreeting() {
  const h = new Date().getHours()
  if (h < 12) return 'Good morning'
  if (h < 17) return 'Good afternoon'
  return 'Good evening'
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

// ── Site Picker ───────────────────────────────────────────────────────────────

function SiteCard({ site, onSelect, onDeleted }) {
  const [deleting, setDeleting] = useState(false)

  async function handleDelete(e) {
    e.stopPropagation()
    if (!window.confirm(
      `Delete "${site.name}"?\n\n` +
      `This will remove the site and its ${site.pipeline_status === 'done' ? 'discovered products' : 'data'} permanently. ` +
      `Your product catalogue and competitor records will not be affected.\n\n` +
      `This cannot be undone.`
    )) return

    setDeleting(true)
    try {
      await sitesApi.remove(site.id)
      onDeleted(site.id)
    } catch (err) {
      alert(`Failed to delete site: ${err.message}`)
      setDeleting(false)
    }
  }

  return (
    <div
      className="card-hover p-6 flex flex-col gap-4 animate-slide-up cursor-pointer"
      onClick={() => onSelect(site)}
    >
      {/* Icon + name */}
      <div className="flex items-start gap-3">
        <div className="w-10 h-10 rounded-xl bg-indigo-50 flex items-center justify-center shrink-0">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" className="w-5 h-5 text-indigo-500">
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 21a9.004 9.004 0 008.716-6.747M12 21a9.004 9.004 0 01-8.716-6.747M12 21c2.485 0 4.5-4.03 4.5-9S14.485 3 12 3m0 18c-2.485 0-4.5-4.03-4.5-9S9.515 3 12 3m0 0a8.997 8.997 0 017.843 4.582M12 3a8.997 8.997 0 00-7.843 4.582m15.686 0A11.953 11.953 0 0112 10.5c-2.998 0-5.74-1.1-7.843-2.918m15.686 0A8.959 8.959 0 0121 12c0 .778-.099 1.533-.284 2.253M3 12a8.96 8.96 0 00.299 2.253" />
          </svg>
        </div>
        <div className="flex-1 min-w-0">
          <h3 className="font-display font-semibold text-slate-900 text-base truncate">
            {site.name}
          </h3>
          <p className="text-xs text-slate-400 truncate mt-0.5">{site.url}</p>
        </div>
      </div>

      {/* Pipeline status + actions */}
      <div className="flex items-center justify-between border-t border-slate-100 pt-4">
        <div>
          {site.pipeline_status === 'done' && (
            <span className="inline-flex items-center gap-1 text-xs text-emerald-600 bg-emerald-50 border border-emerald-200 rounded-full px-2.5 py-0.5 font-medium">
              ✓ Pipeline complete
            </span>
          )}
          {site.pipeline_status === 'running' && (
            <span className="inline-flex items-center gap-1.5 text-xs text-indigo-600 bg-indigo-50 border border-indigo-100 rounded-full px-2.5 py-0.5 font-medium">
              <Spinner size="sm" /> Running
            </span>
          )}
          {site.pipeline_status === 'failed' && (
            <span className="inline-flex items-center gap-1 text-xs text-rose-600 bg-rose-50 border border-rose-200 rounded-full px-2.5 py-0.5 font-medium">
              ✕ Failed
            </span>
          )}
          {(!site.pipeline_status || site.pipeline_status === 'pending') && (
            <span className="inline-flex items-center gap-1 text-xs text-slate-400 bg-slate-100 rounded-full px-2.5 py-0.5">
              Not run yet
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {/* Delete button */}
          <button
            onClick={handleDelete}
            disabled={deleting || site.pipeline_status === 'running'}
            title="Delete site"
            className="p-1.5 rounded-lg text-slate-300 hover:text-rose-500 hover:bg-rose-50 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
          >
            {deleting ? (
              <Spinner size="sm" />
            ) : (
              <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
                <path fillRule="evenodd" d="M9 2a1 1 0 00-.894.553L7.382 4H4a1 1 0 000 2v10a2 2 0 002 2h8a2 2 0 002-2V6a1 1 0 100-2h-3.382l-.724-1.447A1 1 0 0011 2H9zM7 8a1 1 0 012 0v6a1 1 0 11-2 0V8zm5-1a1 1 0 00-1 1v6a1 1 0 102 0V8a1 1 0 00-1-1z" clipRule="evenodd" />
              </svg>
            )}
          </button>

          <span className="text-indigo-500 text-xs font-medium">View products →</span>
        </div>
      </div>
    </div>
  )
}

function SitePicker({ sites, onSelect, onDeleted, user }) {
  return (
    <div className="animate-fade-in">
      <div className="mb-8">
        <h1 className="page-title">
          {getGreeting()},{' '}
          <span className="text-indigo-600">{user?.email?.split('@')[0]}</span>
        </h1>
        <p className="text-slate-500 text-sm mt-1">
          You have {sites.length} site{sites.length !== 1 ? 's' : ''}. Select one to view its products.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {sites.map((site, i) => (
          <div key={site.id} style={{ animationDelay: `${i * 60}ms` }}>
            <SiteCard site={site} onSelect={onSelect} onDeleted={onDeleted} />
          </div>
        ))}
      </div>
    </div>
  )
}

// ── Product card ─────────────────────────────────────────────────────────────

function ProductCard({ product, onNavigate }) {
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
      } catch (_) {
        // non-fatal
      } finally {
        if (!cancelled) setLoading(false)
      }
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
      className="card-hover p-5 flex flex-col gap-4 animate-slide-up"
      onClick={() => onNavigate(product.id)}
    >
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

      <div className="flex items-baseline gap-1.5">
        <span className="text-2xl font-display font-bold text-slate-900">
          {fmt(product.our_price)}
        </span>
        <span className="text-xs text-slate-400 font-medium">our price</span>
      </div>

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
                    <span className="font-medium text-slate-800">{fmt(c.last_price)}</span>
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
            type="text" required autoFocus className="input"
            placeholder="e.g. Samsung Galaxy S24"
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
          <label className="input-label">Our price (£) *</label>
          <input
            type="number" required min="0" step="0.01" className="input"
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

// ── Product list view ─────────────────────────────────────────────────────────

function ProductList({ products, siteName, onNavigate, onAddProduct, onBack, isFiltered }) {
  return (
    <div className="animate-fade-in">
      <div className="flex items-start justify-between mb-8 gap-4">
        <div>
          {onBack && (
            <button
              onClick={onBack}
              className="inline-flex items-center gap-1.5 text-sm text-slate-400 hover:text-indigo-600 transition-colors mb-3"
            >
              <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
                <path fillRule="evenodd" d="M9.707 16.707a1 1 0 01-1.414 0l-6-6a1 1 0 010-1.414l6-6a1 1 0 011.414 1.414L5.414 9H17a1 1 0 110 2H5.414l4.293 4.293a1 1 0 010 1.414z" clipRule="evenodd" />
              </svg>
              All sites
            </button>
          )}

          <h1 className="page-title">
            {siteName
              ? <><span className="text-indigo-600">{siteName}</span> — Products</>
              : <>{getGreeting()}</>
            }
          </h1>
          <p className="text-slate-500 text-sm mt-1">
            {products.length > 0
              ? `Tracking ${products.length} product${products.length !== 1 ? 's' : ''}${siteName ? ` from ${siteName}` : ' across your catalogue'}`
              : isFiltered
              ? `No matched products found for ${siteName}. Run the pipeline first.`
              : 'Add your first product to start tracking competitor prices'}
          </p>
        </div>

        <button className="btn-primary shrink-0" onClick={onAddProduct}>
          <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
            <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
          </svg>
          Add product
        </button>
      </div>

      {products.length === 0 && (
        <div className="card p-12 flex flex-col items-center text-center gap-4">
          <div className="w-14 h-14 rounded-2xl bg-indigo-50 flex items-center justify-center">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" className="w-7 h-7 text-indigo-500">
              <path strokeLinecap="round" strokeLinejoin="round" d="M20.25 7.5l-.625 10.632a2.25 2.25 0 01-2.247 2.118H6.622a2.25 2.25 0 01-2.247-2.118L3.75 7.5M10 11.25h4M3.375 7.5h17.25c.621 0 1.125-.504 1.125-1.125v-1.5c0-.621-.504-1.125-1.125-1.125H3.375c-.621 0-1.125.504-1.125 1.125v1.5c0 .621.504 1.125 1.125 1.125z" />
            </svg>
          </div>
          <div>
            <h3 className="font-display font-semibold text-slate-900 text-lg">
              {isFiltered ? 'No products matched' : 'No products yet'}
            </h3>
            <p className="text-slate-500 text-sm mt-1 max-w-xs">
              {isFiltered
                ? `The pipeline hasn't matched any products to ${siteName} yet. Try running the pipeline from My Sites.`
                : 'Add your first product to start tracking competitor prices and getting repricing recommendations.'}
            </p>
          </div>
          {!isFiltered && (
            <button className="btn-primary" onClick={onAddProduct}>
              <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
                <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
              </svg>
              Add your first product
            </button>
          )}
        </div>
      )}

      {products.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {products.map((p, i) => (
            <div key={p.id} style={{ animationDelay: `${i * 60}ms` }}>
              <ProductCard product={p} onNavigate={onNavigate} />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ── Dashboard ─────────────────────────────────────────────────────────────────

export default function Dashboard() {
  const { user }    = useAuth()
  const navigate    = useNavigate()

  const [products,      setProducts]      = useState([])
  const [sites,         setSites]         = useState([])
  const [selectedSite,  setSelectedSite]  = useState(null)  // TrackedSiteDetail once selected
  const [filteredProds, setFilteredProds] = useState(null)  // null = no filtering
  const [loading,       setLoading]       = useState(true)
  const [siteLoading,   setSiteLoading]   = useState(false)
  const [error,         setError]         = useState(null)
  const [showModal,     setShowModal]     = useState(false)

  const loadAll = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [prods, siteList] = await Promise.all([
        productsApi.list(),
        sitesApi.list(),
      ])
      setProducts(prods)
      setSites(siteList)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { loadAll() }, [loadAll])

  function handleSiteDeleted(siteId) {
    setSites(prev => prev.filter(s => s.id !== siteId))
    // If only one site left after deletion, it will re-render as picker with 1 site
    // If zero sites left, multiSite becomes false and we fall through to product list
  }

  async function handleSiteSelect(site) {
    setSiteLoading(true)
    setError(null)
    try {
      // Fetch site detail which includes discovered_products[]
      const detail = await sitesApi.get(site.id)
      setSelectedSite(detail)

      // Build normalised name set from discovered products
      const discoveredNames = new Set(
        detail.discovered_products.map(dp => dp.name.toLowerCase().trim())
      )

      // Cross-reference against Product records by name (mirrors the backend ilike match)
      const matched = products.filter(p =>
        discoveredNames.has(p.name.toLowerCase().trim())
      )
      setFilteredProds(matched)
    } catch (err) {
      setError(err.message)
    } finally {
      setSiteLoading(false)
    }
  }

  function handleBack() {
    setSelectedSite(null)
    setFilteredProds(null)
  }

  const handleProductCreated = (p) => {
    setProducts(prev => [p, ...prev])
    // New manually-added products won't be in discovered_products yet,
    // so don't inject into filtered view — user will see it on "All products"
  }

  // ── Render ────────────────────────────────────────────────────────────────

  if (loading) return (
    <div className="flex items-center justify-center py-24">
      <Spinner size="lg" />
    </div>
  )

  if (error) return (
    <div className="card p-6 text-center">
      <p className="text-rose-600 text-sm">{error}</p>
      <button className="btn-secondary mt-4" onClick={loadAll}>Retry</button>
    </div>
  )

  if (siteLoading) return (
    <div className="flex items-center justify-center py-24">
      <Spinner size="lg" />
    </div>
  )

  const multiSite = sites.length >= 1

  // Multi-site with no selection yet → show picker
  if (multiSite && !selectedSite) {
    return (
      <>
        <SitePicker sites={sites} onSelect={handleSiteSelect} onDeleted={handleSiteDeleted} user={user} />
        {showModal && (
          <AddProductModal
            onClose={() => setShowModal(false)}
            onCreated={handleProductCreated}
          />
        )}
      </>
    )
  }

  // Single-site, no-site, or a site has been selected → show product list
  const displayProducts = filteredProds !== null ? filteredProds : products

  return (
    <>
      <ProductList
        products={displayProducts}
        siteName={selectedSite?.name ?? null}
        onNavigate={id => navigate(`/products/${id}`)}
        onAddProduct={() => setShowModal(true)}
        onBack={multiSite ? handleBack : null}
        isFiltered={filteredProds !== null}
      />
      {showModal && (
        <AddProductModal
          onClose={() => setShowModal(false)}
          onCreated={handleProductCreated}
        />
      )}
    </>
  )
}
