import { useState, useEffect, useCallback, useRef } from 'react'
import { sitesApi, shopifyApi } from '../api/sites'
import { useAuth } from '../context/AuthContext'
import Spinner from '../components/Spinner'

// ── Helpers ───────────────────────────────────────────────────────────────────

function timeAgo(dateStr) {
  if (!dateStr) return null
  const diff = (Date.now() - new Date(dateStr).getTime()) / 1000
  if (diff < 60)    return 'Just now'
  if (diff < 3600)  return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return `${Math.floor(diff / 86400)}d ago`
}

// ── Stage badge ───────────────────────────────────────────────────────────────

function StageBadge({ status }) {
  if (!status || status === 'pending') {
    return <span className="inline-flex items-center gap-1 text-xs text-slate-400 bg-slate-100 rounded-full px-2.5 py-0.5">Pending</span>
  }
  if (status === 'running' || status === 'crawling') {
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-indigo-600 bg-indigo-50 rounded-full px-2.5 py-0.5 font-medium">
        <Spinner size="sm" /> Running
      </span>
    )
  }
  if (status === 'done') {
    return <span className="inline-flex items-center gap-1 text-xs text-emerald-600 bg-emerald-50 rounded-full px-2.5 py-0.5 font-medium">✓ Done</span>
  }
  if (status === 'failed') {
    return <span className="inline-flex items-center gap-1 text-xs text-rose-600 bg-rose-50 rounded-full px-2.5 py-0.5 font-medium">✕ Failed</span>
  }
  return <span className="inline-flex items-center gap-1 text-xs text-slate-400 bg-slate-100 rounded-full px-2.5 py-0.5">{status}</span>
}

// ── Pipeline progress panel ───────────────────────────────────────────────────

function PipelineProgress({ siteId, onDone }) {
  const [status, setStatus] = useState(null)
  const [error,  setError]  = useState(null)
  const pollRef = useRef(null)

  const fetchStatus = useCallback(async () => {
    try {
      const data = await sitesApi.pipelineStatus(siteId)
      setStatus(data)
      setError(null)

      if (data.pipeline_status === 'done' || data.pipeline_status === 'failed') {
        clearInterval(pollRef.current)
        pollRef.current = null
        if (onDone) onDone(data.pipeline_status)
      }
    } catch (err) {
      setError(err.message)
    }
  }, [siteId, onDone])

  useEffect(() => {
    fetchStatus()
    pollRef.current = setInterval(fetchStatus, 3000)
    return () => clearInterval(pollRef.current)
  }, [fetchStatus])

  if (error) return (
    <p className="text-xs text-rose-500 mt-2">Status check failed: {error}</p>
  )
  if (!status) return (
    <div className="flex items-center gap-2 text-xs text-slate-400 mt-2">
      <Spinner size="sm" /> Loading status…
    </div>
  )

  const stages = [
    {
      label: 'Tier 1 — Site Crawl',
      status: status.crawl_status,
      detail: status.discovered_product_count > 0
        ? `${status.discovered_product_count} products found`
        : null,
      time: status.last_crawled_at,
    },
    {
      label: 'Tier 2 — Competitor Discovery',
      status: status.discovery_status || (status.crawl_status === 'done' && status.pipeline_status === 'running' ? 'running' : null),
      detail: status.competitor_count > 0
        ? `${status.matched_product_count} products matched · ${status.competitor_count} competitors found`
        : null,
      time: status.last_discovered_at,
    },
    {
      label: 'Tier 3 — Initial Price Scrape',
      status: status.scrape_triggered
        ? 'done'
        : (status.discovery_status === 'done' && status.pipeline_status === 'running' ? 'running' : null),
      detail: status.scrape_triggered ? 'Prices collected' : null,
      time: null,
    },
  ]

  return (
    <div className="mt-3 space-y-2 border-t border-slate-100 pt-3">
      {stages.map((stage, i) => (
        <div key={i} className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-xs text-slate-500 font-medium w-5 shrink-0">{i + 1}.</span>
            <div className="min-w-0">
              <p className="text-xs text-slate-700 font-medium">{stage.label}</p>
              {stage.detail && (
                <p className="text-xs text-slate-400">{stage.detail}</p>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {stage.time && (
              <span className="text-xs text-slate-300">{timeAgo(stage.time)}</span>
            )}
            <StageBadge status={stage.status} />
          </div>
        </div>
      ))}

      {status.pipeline_status === 'done' && (
        <div className="mt-3 rounded-xl bg-emerald-50 border border-emerald-200 px-3 py-2 text-xs text-emerald-700 font-medium">
          ✓ Pipeline complete — go to Products to see your AI pricing recommendations.
        </div>
      )}
      {status.pipeline_status === 'failed' && (
        <div className="mt-3 rounded-xl bg-rose-50 border border-rose-200 px-3 py-2 text-xs text-rose-700">
          Pipeline failed at one of the stages. Check the API logs for details.
        </div>
      )}
    </div>
  )
}

// ── Shopify Sync Banner ───────────────────────────────────────────────────────
// Shown only to Shopify merchants (shopify_domain is set on their user record).
// Prominent call-to-action to import products from their store.

function ShopifySyncBanner({ shopDomain, onSyncComplete }) {
  const [syncing,    setSyncing]    = useState(false)
  const [result,     setResult]     = useState(null)   // ShopifySyncResult after success
  const [error,      setError]      = useState(null)

  async function handleSync() {
    setSyncing(true)
    setError(null)
    setResult(null)
    try {
      const data = await shopifyApi.sync()
      setResult(data)
      if (onSyncComplete) onSyncComplete()
    } catch (err) {
      const detail = err.response?.data?.detail || err.message
      setError(detail)
    } finally {
      setSyncing(false)
    }
  }

  // Success state — show result summary
  if (result) {
    return (
      <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-5">
        <div className="flex items-start gap-4">
          <div className="w-10 h-10 rounded-xl bg-emerald-100 flex items-center justify-center shrink-0">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="w-5 h-5 text-emerald-600">
              <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
            </svg>
          </div>
          <div className="flex-1 min-w-0">
            <p className="font-semibold text-emerald-800 text-sm">Shopify sync complete</p>
            <p className="text-emerald-700 text-xs mt-0.5">
              {result.shopify_products_fetched} products fetched from{' '}
              <span className="font-medium">{shopDomain}</span> —{' '}
              {result.shopify_products_created} new, {result.shopify_products_updated} updated.{' '}
              {result.products_created > 0 && (
                <span>{result.products_created} PriceSense products created and ready for the pipeline.</span>
              )}
            </p>
          </div>
          <button
            onClick={() => setResult(null)}
            className="p-1 rounded-lg text-emerald-400 hover:text-emerald-600 hover:bg-emerald-100 transition-colors shrink-0"
            aria-label="Dismiss"
          >
            <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
              <path fillRule="evenodd" d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z" clipRule="evenodd" />
            </svg>
          </button>
        </div>
      </div>
    )
  }

  // Default CTA state
  return (
    <div className="rounded-2xl border-2 border-indigo-200 bg-gradient-to-br from-indigo-50 to-violet-50 p-5">
      <div className="flex items-start gap-4">
        {/* Shopify bag icon */}
        <div className="w-12 h-12 rounded-xl bg-indigo-600 flex items-center justify-center shrink-0 shadow-sm">
          <svg viewBox="0 0 24 24" fill="none" stroke="white" strokeWidth="1.8" className="w-6 h-6">
            <path strokeLinecap="round" strokeLinejoin="round" d="M16 11V7a4 4 0 00-8 0v4M5 9h14l1 12H4L5 9z" />
          </svg>
        </div>

        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <p className="font-display font-bold text-indigo-900 text-base">
              Import your Shopify products
            </p>
            <span className="inline-flex items-center text-xs font-medium bg-indigo-100 text-indigo-700 rounded-full px-2 py-0.5">
              {shopDomain}
            </span>
          </div>
          <p className="text-sm text-indigo-700 mt-1 leading-relaxed">
            Pull all your products directly from Shopify — no manual entry needed.
            PriceSense will automatically set up each product so you can run
            competitor discovery straight away.
          </p>

          {error && (
            <p className="mt-2 text-xs text-rose-600 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
              {error}
            </p>
          )}

          <div className="mt-4 flex items-center gap-3 flex-wrap">
            <button
              onClick={handleSync}
              disabled={syncing}
              className="inline-flex items-center gap-2 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 disabled:cursor-not-allowed text-white font-semibold text-sm rounded-xl px-5 py-2.5 transition-colors shadow-sm"
            >
              {syncing ? (
                <>
                  <Spinner size="sm" />
                  Syncing products…
                </>
              ) : (
                <>
                  {/* Sync arrows icon */}
                  <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
                    <path fillRule="evenodd" d="M4 2a1 1 0 011 1v2.101a7.002 7.002 0 0111.601 2.566 1 1 0 11-1.885.666A5.002 5.002 0 005.999 7H9a1 1 0 010 2H4a1 1 0 01-1-1V3a1 1 0 011-1zm.008 9.057a1 1 0 011.276.61A5.002 5.002 0 0014.001 13H11a1 1 0 110-2h5a1 1 0 011 1v5a1 1 0 11-2 0v-2.101a7.002 7.002 0 01-11.601-2.566 1 1 0 01.61-1.276z" clipRule="evenodd" />
                  </svg>
                  Sync products from Shopify
                </>
              )}
            </button>
            <p className="text-xs text-indigo-500">
              Safe to run multiple times — existing products are updated, not duplicated.
            </p>
          </div>
        </div>
      </div>
    </div>
  )
}

// ── Site card ─────────────────────────────────────────────────────────────────

function SiteCard({ site, onDeleted, onPipelineStarted }) {
  const [launching,  setLaunching]  = useState(false)
  const [deleting,   setDeleting]   = useState(false)
  const [showStatus, setShowStatus] = useState(
    site.pipeline_status === 'running'
  )
  const [pipelineDone, setPipelineDone] = useState(
    site.pipeline_status === 'done' || site.pipeline_status === 'failed'
  )

  async function handleRunPipeline() {
    if (!window.confirm(
      `Run the full pipeline for "${site.name}"?\n\n` +
      'This will:\n' +
      '1. Crawl your site for products\n' +
      '2. Search for competitor URLs\n' +
      '3. Scrape initial competitor prices\n\n' +
      'This may take a few minutes.'
    )) return

    setLaunching(true)
    try {
      await sitesApi.runPipeline(site.id)
      setShowStatus(true)
      setPipelineDone(false)
      if (onPipelineStarted) onPipelineStarted(site.id)
    } catch (err) {
      alert(`Failed to start pipeline: ${err.message}`)
    } finally {
      setLaunching(false)
    }
  }

  async function handleDelete() {
    if (!window.confirm(`Delete "${site.name}" and all its data? This cannot be undone.`)) return
    setDeleting(true)
    try {
      await sitesApi.remove(site.id)
      onDeleted(site.id)
    } catch (err) {
      alert(`Failed to delete site: ${err.message}`)
      setDeleting(false)
    }
  }

  const isRunning = site.pipeline_status === 'running'
  const isDone    = site.pipeline_status === 'done'
  const isFailed  = site.pipeline_status === 'failed'

  return (
    <div className="card p-5">
      {/* Header */}
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 flex-wrap">
            <h3 className="font-display font-semibold text-slate-800 text-sm truncate">
              {site.name}
            </h3>
            <StageBadge status={site.pipeline_status || 'pending'} />
          </div>
          <a
            href={site.url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs text-indigo-500 hover:underline truncate block mt-0.5"
          >
            {site.url}
          </a>
          {site.last_pipeline_at && (
            <p className="text-xs text-slate-400 mt-0.5">
              Last run {timeAgo(site.last_pipeline_at)}
            </p>
          )}
        </div>

        {/* Actions */}
        <div className="flex items-center gap-1.5 shrink-0">
          {isDone && (
            <button
              className="btn-secondary text-xs py-1 px-2.5"
              onClick={() => setShowStatus(v => !v)}
            >
              {showStatus ? 'Hide' : 'Details'}
            </button>
          )}

          <button
            className="btn-primary text-xs py-1 px-2.5 disabled:opacity-50"
            onClick={handleRunPipeline}
            disabled={launching || isRunning}
          >
            {launching ? <Spinner size="sm" /> : null}
            {isRunning ? 'Running…' : isFailed ? 'Retry pipeline' : isDone ? 'Re-run pipeline' : 'Run pipeline'}
          </button>

          <button
            className="p-1.5 rounded-lg text-slate-400 hover:text-rose-500 hover:bg-rose-50 transition-colors disabled:opacity-40"
            onClick={handleDelete}
            disabled={deleting || isRunning}
            title="Delete site"
          >
            {deleting ? (
              <Spinner size="sm" />
            ) : (
              <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
                <path fillRule="evenodd" d="M9 2a1 1 0 00-.894.553L7.382 4H4a1 1 0 000 2v10a2 2 0 002 2h8a2 2 0 002-2V6a1 1 0 100-2h-3.382l-.724-1.447A1 1 0 0011 2H9zM7 8a1 1 0 012 0v6a1 1 0 11-2 0V8zm5-1a1 1 0 00-1 1v6a1 1 0 102 0V8a1 1 0 00-1-1z" clipRule="evenodd" />
              </svg>
            )}
          </button>
        </div>
      </div>

      {/* Pipeline progress — show while running or when user clicks Details */}
      {(showStatus || isRunning) && (
        <PipelineProgress
          siteId={site.id}
          onDone={(finalStatus) => {
            setPipelineDone(true)
          }}
        />
      )}
    </div>
  )
}

// ── Add site modal ────────────────────────────────────────────────────────────

function AddSiteModal({ onClose, onCreated }) {
  const [form,    setForm]    = useState({ url: '', name: '' })
  const [error,   setError]   = useState(null)
  const [loading, setLoading] = useState(false)

  function handleUrlChange(e) {
    const url = e.target.value
    setForm(f => ({
      ...f,
      url,
      name: f.name || (() => {
        try {
          const host = new URL(url).hostname.replace(/^www\./, '')
          return host.split('.')[0].charAt(0).toUpperCase() + host.split('.')[0].slice(1)
        } catch {
          return f.name
        }
      })(),
    }))
  }

  async function handleSubmit(e) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const site = await sitesApi.create({
        url: form.url.trim(),
        name: form.name.trim(),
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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 backdrop-blur-sm p-4">
      <div className="bg-white rounded-2xl shadow-xl w-full max-w-md p-6 animate-fade-in">
        <div className="flex items-center justify-between mb-5">
          <h2 className="font-display font-bold text-slate-800 text-lg">Add your site</h2>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100 transition-colors"
          >
            <svg viewBox="0 0 20 20" fill="currentColor" className="w-5 h-5">
              <path fillRule="evenodd" d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z" clipRule="evenodd" />
            </svg>
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="input-label">Site URL *</label>
            <input
              type="url"
              required
              autoFocus
              className="input"
              placeholder="https://www.yourstore.com"
              value={form.url}
              onChange={handleUrlChange}
            />
          </div>
          <div>
            <label className="input-label">Display name *</label>
            <input
              type="text"
              required
              className="input"
              placeholder="My Store"
              value={form.name}
              onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
            />
          </div>

          <div className="bg-indigo-50 border border-indigo-100 rounded-xl px-3 py-2.5 text-xs text-indigo-700">
            <strong>What happens next:</strong> After adding your site, click
            <strong> Run Pipeline</strong> to automatically discover your products,
            find competitors, and collect their prices.
          </div>

          {error && (
            <p className="text-rose-600 text-sm bg-rose-50 border border-rose-200 rounded-xl px-3 py-2">
              {error}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button type="button" className="btn-secondary" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn-primary" disabled={loading}>
              {loading ? <Spinner size="sm" /> : null}
              {loading ? 'Adding…' : 'Add site'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function Sites() {
  const { user, loading: authLoading } = useAuth()
  const [sites,   setSites]   = useState([])
  const [loading, setLoading] = useState(true)
  const [error,   setError]   = useState(null)
  const [showAdd, setShowAdd] = useState(false)

  // Derived — set when user authenticated via Shopify OAuth
  const shopDomain = user?.shopify_domain || null

  const loadSites = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await sitesApi.list()
      setSites(data)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { loadSites() }, [loadSites])

  if (authLoading || loading) return (
    <div className="flex items-center justify-center py-24">
      <Spinner size="lg" />
    </div>
  )

  return (
    <div className="animate-fade-in space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="page-title">My Sites</h1>
          <p className="text-sm text-slate-400 mt-0.5">
            {shopDomain
              ? 'Import your products from Shopify, then run the pipeline to discover competitors.'
              : 'Add your store and run the pipeline to automatically discover products and competitors.'}
          </p>
        </div>
        {/* Only show the manual "Add site" button for non-Shopify users */}
        {!shopDomain && (
          <button className="btn-primary" onClick={() => setShowAdd(true)}>
            <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
              <path fillRule="evenodd" d="M10 3a1 1 0 011 1v5h5a1 1 0 110 2h-5v5a1 1 0 11-2 0v-5H4a1 1 0 110-2h5V4a1 1 0 011-1z" clipRule="evenodd" />
            </svg>
            Add site
          </button>
        )}
      </div>

      {/* ── Shopify sync banner — shown only to Shopify merchants ── */}
      {shopDomain && (
        <ShopifySyncBanner
          shopDomain={shopDomain}
          onSyncComplete={loadSites}
        />
      )}

      {error && (
        <div className="card p-6 text-center">
          <p className="text-rose-600 text-sm">{error}</p>
          <button className="btn-secondary mt-3" onClick={loadSites}>Retry</button>
        </div>
      )}

      {/* Site list */}
      {!error && sites.length === 0 ? (
        <div className="card p-12 text-center">
          <div className="w-12 h-12 rounded-2xl bg-indigo-50 flex items-center justify-center mx-auto mb-4">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" className="w-6 h-6 text-indigo-400">
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 21a9.004 9.004 0 008.716-6.747M12 21a9.004 9.004 0 01-8.716-6.747M12 21c2.485 0 4.5-4.03 4.5-9S14.485 3 12 3m0 18c-2.485 0-4.5-4.03-4.5-9S9.515 3 12 3m0 0a8.997 8.997 0 017.843 4.582M12 3a8.997 8.997 0 00-7.843 4.582m15.686 0A11.953 11.953 0 0112 10.5c-2.998 0-5.74-1.1-7.843-2.918m15.686 0A8.959 8.959 0 0121 12c0 .778-.099 1.533-.284 2.253M3 12a8.96 8.96 0 00.299 2.253" />
            </svg>
          </div>
          <h3 className="font-display font-semibold text-slate-700 mb-1">
            {shopDomain ? 'No products synced yet' : 'No sites yet'}
          </h3>
          <p className="text-sm text-slate-400 mb-4">
            {shopDomain
              ? 'Use the sync button above to import your products from Shopify.'
              : 'Add your store URL and run the pipeline to get started.'}
          </p>
          {!shopDomain && (
            <button className="btn-primary mx-auto" onClick={() => setShowAdd(true)}>
              Add your site
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          {sites.map(site => (
            <SiteCard
              key={site.id}
              site={site}
              onDeleted={id => setSites(prev => prev.filter(s => s.id !== id))}
              onPipelineStarted={() => {
                setTimeout(loadSites, 500)
              }}
            />
          ))}
        </div>
      )}

      {showAdd && (
        <AddSiteModal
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
