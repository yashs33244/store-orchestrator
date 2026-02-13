import { useState, useEffect, useCallback } from 'react'
import './App.css'

function App() {
  const [stores, setStores] = useState([])
  const [newStoreName, setNewStoreName] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [lastUpdate, setLastUpdate] = useState(new Date())
  const [auditLog, setAuditLog] = useState([])
  const [showAudit, setShowAudit] = useState(false)

  const fetchStores = useCallback(async () => {
    try {
      const response = await fetch('/api/stores')
      if (!response.ok) throw new Error('Failed to fetch stores')
      const data = await response.json()
      setStores(data)
      setLastUpdate(new Date())
    } catch (err) {
      // Only show persistent errors, not transient network blips
      console.error('Fetch error:', err.message)
    }
  }, [])

  const fetchAuditLog = useCallback(async () => {
    try {
      const response = await fetch('/api/audit-log?limit=20')
      if (response.ok) {
        const data = await response.json()
        setAuditLog(data.reverse())
      }
    } catch (err) {
      console.error('Audit fetch error:', err.message)
    }
  }, [])

  useEffect(() => {
    fetchStores()
    const interval = setInterval(fetchStores, 3000)
    return () => clearInterval(interval)
  }, [fetchStores])

  useEffect(() => {
    if (showAudit) {
      fetchAuditLog()
      const interval = setInterval(fetchAuditLog, 5000)
      return () => clearInterval(interval)
    }
  }, [showAudit, fetchAuditLog])

  const handleCreateStore = async (e) => {
    e.preventDefault()
    if (!newStoreName) return

    setLoading(true)
    setError(null)

    try {
      const response = await fetch('/api/stores', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: newStoreName, type: 'medusa' }),
      })

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}))
        throw new Error(errData.detail || `HTTP ${response.status}`)
      }
      
      await fetchStores()
      setNewStoreName('')
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const handleDeleteStore = async (id) => {
    if (!confirm('CONFIRM DELETION: This action cannot be undone.')) return

    setStores(stores.map(s => s.id === id ? { ...s, status: 'Deleting' } : s))

    try {
      const response = await fetch(`/api/stores/${id}`, { method: 'DELETE' })
      if (!response.ok) throw new Error('Delete failed')
      // Let the next poll pick up the change
    } catch (err) {
      setError(err.message)
      fetchStores()
    }
  }

  const handleRetryStore = async (id) => {
    try {
      const response = await fetch(`/api/stores/${id}/retry`, { method: 'POST' })
      if (!response.ok) throw new Error('Retry failed')
      await fetchStores()
    } catch (err) {
      setError(err.message)
    }
  }

  const activeStores = stores.filter(s => s.status !== 'Deleted')

  return (
    <div className="container">
      <header>
        <div>
          <div className="subtitle">System: Online</div>
          <h1>Orchestrator</h1>
        </div>
        <div className="header-right">
          <div className="stats">
            <span className="stat-item">{activeStores.length} INSTANCES</span>
            <span className="stat-item">{activeStores.filter(s => s.status === 'Ready').length} READY</span>
          </div>
          <div className="subtitle">
            Last updated: {lastUpdate.toLocaleTimeString()}
          </div>
        </div>
      </header>

      {loading && <div className="loader-bar" />}
      
      <main>
        <section className="create-store panel">
          <h2>// Initialize New Instance</h2>
          <form onSubmit={handleCreateStore}>
            <div className="input-group">
              <input
                type="text"
                placeholder="ENTER_STORE_IDENTIFIER"
                value={newStoreName}
                onChange={(e) => setNewStoreName(e.target.value.toUpperCase())}
                disabled={loading}
                autoFocus
              />
              <button type="submit" disabled={loading || !newStoreName}>
                {loading ? 'INITIALIZING...' : 'DEPLOY'}
              </button>
            </div>
          </form>
          {error && (
            <div className="error" onClick={() => setError(null)}>
              ERROR: {error} <span style={{opacity: 0.5}}>(click to dismiss)</span>
            </div>
          )}
        </section>

        <section className="store-list">
          <div className="grid">
            {activeStores.map((store) => (
              <div key={store.id} className={`panel store-card ${store.status === 'Provisioning' ? 'pulse-border' : ''}`}>
                <div className="card-header">
                  <div>
                    <h3 className="store-name">{store.name}</h3>
                    <div className="store-id">ID: {store.id}</div>
                    {store.namespace && (
                      <div className="store-id">NS: {store.namespace}</div>
                    )}
                  </div>
                  <div className="status-badge" data-status={store.status}>
                    {store.status}
                    {store.status === 'Provisioning' && store.retry_count > 0 && (
                      <span> ({store.retry_count}/3)</span>
                    )}
                  </div>
                </div>
                
                <div className="card-body">
                  <div className="info-row">
                    <span>TYPE</span>
                    <span>{store.type.toUpperCase()}</span>
                  </div>
                  <div className="info-row">
                    <span>CREATED</span>
                    <span>{new Date(store.created_at).toLocaleString()}</span>
                  </div>
                  {store.provisioned_at && (
                    <div className="info-row">
                      <span>PROVISIONED</span>
                      <span>{new Date(store.provisioned_at).toLocaleString()}</span>
                    </div>
                  )}
                  <div className="info-row">
                    <span>STOREFRONT</span>
                    {store.status === 'Ready' && store.url ? (
                      <a href={store.url} target="_blank" rel="noreferrer">OPEN LINK &#8599;</a>
                    ) : (
                      <span>PENDING...</span>
                    )}
                  </div>
                  <div className="info-row">
                    <span>ADMIN API</span>
                    {store.status === 'Ready' && store.admin_url ? (
                      <a href={store.admin_url} target="_blank" rel="noreferrer">OPEN LINK &#8599;</a>
                    ) : (
                      <span>PENDING...</span>
                    )}
                  </div>
                  {store.error_message && (
                    <div className="error-inline">{store.error_message}</div>
                  )}
                </div>

                <div className="card-actions">
                  {store.status === 'Failed' && (
                    <button 
                      className="retry-btn"
                      onClick={() => handleRetryStore(store.id)}
                    >
                      RETRY PROVISIONING
                    </button>
                  )}
                  <button 
                    className="delete-btn"
                    onClick={() => handleDeleteStore(store.id)}
                    disabled={store.status === 'Deleting'}
                  >
                    {store.status === 'Deleting' ? 'TERMINATING...' : 'TERMINATE INSTANCE'}
                  </button>
                </div>
              </div>
            ))}
            
            {activeStores.length === 0 && (
              <div className="panel store-card" style={{ opacity: 0.5, borderStyle: 'dashed' }}>
                <div className="card-body" style={{ textAlign: 'center', padding: '3rem 0' }}>
                  NO ACTIVE INSTANCES FOUND
                </div>
              </div>
            )}
          </div>
        </section>
        
        <div className="audit-section">
          <button 
            className="audit-toggle"
            onClick={() => setShowAudit(!showAudit)}
          >
            {showAudit ? '// HIDE AUDIT LOG' : '// SHOW AUDIT LOG'}
          </button>
          {showAudit && (
            <div className="log-output">
              {auditLog.length === 0 && <span>&gt; NO AUDIT ENTRIES YET_</span>}
              {auditLog.map((entry, i) => (
                <div key={i} className={`log-entry log-${entry.action?.includes('ERROR') || entry.action?.includes('FAILED') ? 'error' : entry.action?.includes('SUCCESS') ? 'success' : 'info'}`}>
                  &gt; [{entry.timestamp?.split('T')[1]?.split('.')[0] || ''}] {entry.action} | {entry.store_id} | {entry.details}
                </div>
              ))}
            </div>
          )}
        </div>
      </main>
    </div>
  )
}

export default App
