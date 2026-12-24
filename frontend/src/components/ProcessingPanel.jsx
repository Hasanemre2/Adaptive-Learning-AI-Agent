import { useState } from 'react'
import { api } from '../api'
import { STAGES } from '../format'
import Icon from './Icon'

// Shown instead of the topics while a document is analyzed, or when that failed.
export default function ProcessingPanel({ doc, onRetried }) {
  const [retrying, setRetrying] = useState(false)
  const [error, setError] = useState(null)

  const retry = async () => {
    setRetrying(true)
    setError(null)
    try {
      onRetried(await api.retryDocument(doc.id))
    } catch (e) {
      setError(e)
    }
    setRetrying(false)
  }

  if (doc.status === 'failed') {
    return (
      <section className="status failed">
        <Icon name="alert" size={20} />
        <div>
          <p><strong>The document could not be analyzed</strong></p>
          <p className="muted">{doc.error}</p>
          <button type="button" className="btn btn-primary btn-sm" onClick={retry} disabled={retrying}>
            {retrying ? 'Starting…' : 'Try again'}
          </button>
          {error && <p className="error">{error.message}</p>}
        </div>
      </section>
    )
  }

  const current = STAGES.findIndex(([stage]) => stage === doc.stage)
  return (
    <section className="status" aria-live="polite">
      <span className="spinner" />
      <div className="status-body">
        <p><strong>Content analysis in progress</strong></p>
        <ol className="stepper">
          {STAGES.map(([stage, label], i) => (
            <li key={stage} className={i < current ? 'done' : i === current ? 'current' : ''}>
              <span className="stepper-dot">{i < current ? <Icon name="check" size={12} /> : i + 1}</span>
              {label}
            </li>
          ))}
        </ol>
        <p className="muted small">This usually takes a few seconds. You can leave this page meanwhile.</p>
      </div>
    </section>
  )
}
