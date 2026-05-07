import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { productsApi } from '../api/products'
import { sitesApi } from '../api/sites'
import Spinner from '../components/Spinner'
import Modal from '../components/Modal'

// ── Helpers ───────────────────────────────────────────────────────────────────

function getGreeting() {
  const h = new Date().getHours()
  if (h < 12) return 'Good morning'
  if (h < 17) return 'Good afternoon'
  return 'Good evening'
}

// ── Add Store Modal ───────────────────────────────────────────────────────────

function AddStoreModal({ onClose, onCreated }) {
  const [form,    setForm]    = useState({ name: '', url: '' })
  const [error,   setError]   = useState(null)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const site = await sitesApi.create({
        name: form.name.trim(),
        url:  form.url.trim() || null,
      })
      onCreated(site)
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal title="Add your store" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className="input-label">Store name *</label>
          <input
            type="text" required autoFocus className="input"
            placeholder="e.g. Drench, My Lighting Store"
            value={form.name}
            onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
          />
        </div>
        <div>
          <label className="input-label">
            Store URL{' '}
            <span className="text-slate-400 font-normal">(optional)</span>
          </label>
          <input
            type="url" className="input"
            placeholder="https://www.yourstore.com"
            value={form.url}
            onChange={e => setForm(f => ({ ...f, url: e.target.value }))}
          />
          <p className="text-xs text-slate-400 mt-1">
            Add a URL if you want to use the automatic site crawler later.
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
            {loading ? 'Adding…' : 'Add store'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// ── Store Card ────────────────────────────────────────────────────────────────

function StoreCard({ site, productCount, onDeleted }) {
  const navigate   = useNavigate()
  const [deleting, setDeleting] = useState(false)

  async function handleDelete(e) {
    e.stopPropagation()
    if (!window.confirm(
      `Delete "${site.name}"?\n\nAll products and competitor data for this store will be permanently removed.`
    )) return
    setDeleting(true)
    try {
      await sitesApi.remove(site.id)
      onDeleted(site.id)
    } catch (err) {
      alert(`Failed to delete: ${err.message}`)
      setDeleting(false)
    }
  }

  return (
    <div className="card p-6 flex flex-col gap-4 animate-slide-up">
      {/* Store icon + name */}
      <div className="flex items-start gap-3">
        <div className="w-10 h-10 rounded-xl bg-indigo-50 flex items-center justify-center shrink-0">
          <svg viewBox="0 0 20 20" fill="currentColor" className="w-5 h-5 text-indigo-500">
            <path d="M3 1a1 1 0 000 2h1.22l.305 1.222a.997.997 0 00.01.042l1.358 5.43-.893.892C3.74 11.846 4.632 14 6.414 14H15a1 1 0 000-2H6.414l1-1H14a1 1 0 00.894-.553l3-6A1 1 0 0017 3H6.28l-.31-1.243A1 1 0 005 1H3zM16 16.5a1.5 1.5 0 11-3 0 1.5 1.5 0 013 0zM6.5 18a1.5 1.5 0 100-3 1.5 1.5 0 000 3z" />
          </svg>
        </div>
        <div className="flex-1 min-w-0">
          <h2 className="font-display font-bold text-slate-900 text-base leading-tight truncate">
            {site.name}
          </h2>
          {site.url
            ? (
              <a
                href={site.url}
                target="_blank"
                rel="noopener noreferrer"
                onClick={e => e.stopPropagation()}
                className="text-xs text-indigo-400 hover:underline truncate block mt-0.5"
              >
                {site.url}
              </a>
            )
            : <p className="text-xs text-slate-300 mt-0.5">No website URL</p>
          }
        </div>
      </div>

      {/* Product count */}
      <div className="flex items-baseline gap-1.5">
        <span className="text-3xl font-display font-bold text-slate-900">
          {productCount}
        </span>
        <span className="text-sm text-slate-400 font-medium">
          product{productCount !== 1 ? 's' : ''} tracked
        </span>
      </div>

      {/* Actions */}
      <div className="flex items-center gap-2 pt-2 border-t border-slate-100">
        <button
          className="btn-primary flex-1"
          onClick={() => navigate(`/stores/${site.id}`)}
        >
          <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
            <path d="M10 12a2 2 0 100-4 2 2 0 000 4z" />
            <path fillRule="evenodd" d="M.458 10C1.732 5.943 5.522 3 10 3s8.268 2.943 9.542 7c-1.274 4.057-5.064 7-9.542 7S1.732 14.057.458 10zM14 10a4 4 0 11-8 0 4 4 0 018 0z" clipRule="evenodd" />
          </svg>
          View products
        </button>
        <button
          className="btn-danger px-3"
          onClick={handleDelete}
          disabled={deleting}
          title="Delete store"
        >
          {deleting ? <Spinner size="sm" /> : (
            <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
              <path fillRule="evenodd" d="M9 2a1 1 0 00-.894.553L7.382 4H4a1 1 0 000 2v10a2 2 0 002 2h8a2 2 0 002-2V6a1 1 0 100-2h-3.382l-.724-1.447A1 1 0 0011 2H9zM7 8a1 1 0 012 0v6a1 1 0 11-2 0V8zm5-1a1 1 0 00-1 1v6a1 1 0 102 0V8a1 1 0 00-1-1z" clipRule="evenodd" />
            </svg>
          )}
        </button>
      </div>
    </div>
  )
}

// ── Empty state ───────────────────────────────────────────────────────────────

function EmptyState({ onAddStore }) {
  return (
    <div className="card p-14 flex flex-col items-center text-center gap-5">
      <div className="w-16 h-16 rounded-2xl bg-indigo-50 flex items-center justify-center">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" className="w-8 h-8 text-indigo-400">
          <path strokeLinecap="round" strokeLinejoin="round" d="M13.5 21v-7.5a.75.75 0 01.75-.75h3a.75.75 0 01.75.75V21m-4.5 0H2.36m11.14 0H18m0 0h3.64m-1.39 0V9.349m-16.5 11.65V9.35m0 0a3.001 3.001 0 003.75-.615A2.993 2.993 0 009.75 9.75c.896 0 1.7-.393 2.25-1.016a2.993 2.993 0 002.25 1.016c.896 0 1.7-.393 2.25-1.016a3.001 3.001 0 003.75.614m-16.5 0a3.004 3.004 0 01-.621-4.72L4.318 3.44A1.5 1.5 0 015.378 3h13.243a1.5 1.5 0 011.06.44l1.19 1.189a3 3 0 01-.621 4.72m-13.5 8.65h3.75a.75.75 0 00.75-.75V13.5a.75.75 0 00-.75-.75H6.75a.75.75 0 00-.75.75v3.75c0 .415.336.75.75.75z" />
        </svg>
      </div>
      <div>
        <h3 className="font-display font-bold text-slate-900 text-xl">Welcome to PriceSense</h3>
        <p className="text-slate-500 text-sm mt-2 max-w-sm leading-relaxed">
          Start by adding your store. Then add your products and let PriceSense
          find competitors and track their prices automatically.
        </p>
      </div>
      <button className="btn-primary" onClick={onAddStore}>
        <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
          <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
        </svg>
        Add your store
      </button>
    </div>
  )
}

// ── Dashboard ─────────────────────────────────────────────────────────────────

export default function Dashboard() {
  const { user }  = useAuth()
  const [sites,    setSites]    = useState([])
  const [products, setProducts] = useState([])
  const [loading,  setLoading]  = useState(true)
  const [error,    setError]    = useState(null)
  const [showAdd,  setShowAdd]  = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [sitesData, productsData] = await Promise.all([
        sitesApi.list(),
        productsApi.list(),
      ])
      setSites(sitesData)
      setProducts(productsData)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  function productCountForSite(siteId) {
    return products.filter(p => p.site_id === siteId).length
  }

  return (
    <div className="animate-fade-in space-y-6">
      {/* ── Header ───────────────────────────────── */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="page-title">
            {getGreeting()},{' '}
            <span className="text-indigo-600">{user?.email?.split('@')[0]}</span>
          </h1>
          <p className="text-slate-400 text-sm mt-0.5">
            {sites.length > 0
              ? `${sites.length} store${sites.length !== 1 ? 's' : ''} · ${products.length} product${products.length !== 1 ? 's' : ''} tracked`
              : 'Add your store to get started'}
          </p>
        </div>
        {sites.length > 0 && (
          <button className="btn-primary shrink-0" onClick={() => setShowAdd(true)}>
            <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
              <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
            </svg>
            Add store
          </button>
        )}
      </div>

      {/* ── Loading ───────────────────────────────── */}
      {loading && (
        <div className="flex items-center justify-center py-24">
          <Spinner size="lg" />
        </div>
      )}

      {/* ── Error ────────────────────────────────── */}
      {!loading && error && (
        <div className="card p-6 text-center">
          <p className="text-rose-600 text-sm">{error}</p>
          <button className="btn-secondary mt-4" onClick={load}>Retry</button>
        </div>
      )}

      {/* ── Empty state ───────────────────────────── */}
      {!loading && !error && sites.length === 0 && (
        <EmptyState onAddStore={() => setShowAdd(true)} />
      )}

      {/* ── Store cards ───────────────────────────── */}
      {!loading && !error && sites.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {sites.map((site, i) => (
            <div key={site.id} style={{ animationDelay: `${i * 60}ms` }}>
              <StoreCard
                site={site}
                productCount={productCountForSite(site.id)}
                onDeleted={id => setSites(prev => prev.filter(s => s.id !== id))}
              />
            </div>
          ))}
        </div>
      )}

      {/* ── Add store modal ───────────────────────── */}
      {showAdd && (
        <AddStoreModal
          onClose={() => setShowAdd(false)}
          onCreated={site => {
            setSites(prev => [site, ...prev])
            setShowAdd(false)
          }}
        />
      )}
    </div>
  )
}
