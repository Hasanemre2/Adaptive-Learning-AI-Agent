import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import Icon from '../components/Icon'
import MasteryBar from '../components/MasteryBar'
import Workflow from '../components/Workflow'
import { formatDate } from '../format'
import { useApi, usePolling } from '../useApi'

export default function DocumentsPage() {
  const { data: documents, error, loading, reload } = useApi(() => api.listDocuments(), [])
  usePolling(Boolean(documents?.some((d) => d.status === 'processing')), reload)

  const remove = async (doc) => {
    if (!window.confirm(`Delete "${doc.filename}" and all its quizzes?`)) return
    await api.deleteDocument(doc.id)
    reload()
  }

  return (
    <>
      <header className="page-header">
        <h1>Document-based knowledge assessment</h1>
        <p className="lead">
          Upload a study document. The agent finds its key topics, asks you questions, evaluates your answers,
          shows which pages to revise for your weak topics and then reassesses you on them.
        </p>
        <Workflow />
      </header>

      <UploadArea onUploaded={reload} />

      <section className="section">
        <div className="section-head">
          <h2>Your documents</h2>
          {documents?.length > 0 && <span className="muted small">{documents.length} total</span>}
        </div>
        {loading && !documents ? (
          <div className="skeleton" />
        ) : error ? (
          <p className="error">{error.message}</p>
        ) : documents.length === 0 ? (
          <p className="empty">No documents yet. Upload a PDF or DOCX file to start.</p>
        ) : (
          <ul className="doc-list">
            {documents.map((doc) => <DocumentRow key={doc.id} doc={doc} onDelete={() => remove(doc)} />)}
          </ul>
        )}
      </section>
    </>
  )
}

function DocumentRow({ doc, onDelete }) {
  return (
    <li className="doc-row">
      <Link to={`/documents/${doc.id}`} className="doc-row-link">
        <span className="file-type">{doc.file_type.toUpperCase()}</span>
        <span className="doc-row-main">
          <span className="doc-row-name">{doc.filename}</span>
          <span className="muted small">
            {formatDate(doc.created_at)}
            {doc.status === 'ready' && ` · ${doc.num_topics} topics · ${doc.num_quizzes} quizzes`}
          </span>
        </span>
        <span className="doc-row-state">
          {doc.status === 'processing' ? (
            <span className="muted small"><span className="spinner small" /> Analyzing…</span>
          ) : doc.status === 'failed' ? (
            <span className="text-low small">Analysis failed</span>
          ) : doc.num_quizzes === 0 ? (
            <span className="muted small">Ready for first quiz</span>
          ) : (
            <MasteryBar value={doc.overall_mastery} />
          )}
        </span>
      </Link>
      <button type="button" className="icon-btn" title="Delete" aria-label={`Delete ${doc.filename}`} onClick={onDelete}>
        <Icon name="trash" size={16} />
      </button>
    </li>
  )
}

// Upload one or several files; each one is analyzed on its own in the background.
function UploadArea({ onUploaded }) {
  const input = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [items, setItems] = useState([]) // {name, state: 'uploading' | 'done' | 'error', message, id}

  const upload = async (files) => {
    const list = [...files]
    if (!list.length) return
    setItems((old) => [...list.map((f) => ({ name: f.name, state: 'uploading' })), ...old].slice(0, 6))
    await Promise.all(list.map(async (file) => {
      try {
        const doc = await api.uploadDocument(file)
        setItems((old) => old.map((it) => (it.name === file.name && it.state === 'uploading' ? { ...it, state: 'done', id: doc.id } : it)))
      } catch (err) {
        setItems((old) => old.map((it) => (it.name === file.name && it.state === 'uploading' ? { ...it, state: 'error', message: err.message } : it)))
      }
    }))
    onUploaded()
  }

  return (
    <section>
      <div
        className={`dropzone ${dragging ? 'dragging' : ''}`}
        role="button"
        tabIndex={0}
        onClick={() => input.current.click()}
        onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && input.current.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); upload(e.dataTransfer.files) }}
      >
        <input ref={input} type="file" accept=".pdf,.docx" multiple hidden
               onChange={(e) => { upload(e.target.files); e.target.value = '' }} />
        <Icon name="upload" size={20} />
        <span><strong>Choose a file</strong> or drop it here</span>
        <span className="muted small">PDF or DOCX</span>
      </div>
      {items.length > 0 && (
        <ul className="upload-list">
          {items.map((it, i) => (
            <li key={`${it.name}-${i}`} className={it.state}>
              {it.state === 'uploading' ? <span className="spinner small" /> : <Icon name={it.state === 'done' ? 'check' : 'alert'} size={14} />}
              <span className="upload-name">{it.name}</span>
              {it.state === 'uploading' && <span className="muted small">Uploading…</span>}
              {it.state === 'done' && <Link to={`/documents/${it.id}`} className="small">Open</Link>}
              {it.state === 'error' && <span className="small">{it.message}</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
