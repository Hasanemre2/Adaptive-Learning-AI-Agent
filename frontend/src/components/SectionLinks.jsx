import { useEffect, useState } from 'react'
import { api } from '../api'

// Chips for document sections ("Page 4 - Heading"). Clicking one shows its text.
export default function SectionLinks({ documentId, sections, label }) {
  const [open, setOpen] = useState(null)
  if (!sections?.length) return null
  return (
    <>
      <div className="chips">
        {label && <span className="chips-label">{label}</span>}
        {sections.map((s) => (
          <button key={s.id} type="button" className="chip" onClick={() => setOpen(s)}>
            {s.label}
          </button>
        ))}
      </div>
      {open && <SectionModal documentId={documentId} section={open} onClose={() => setOpen(null)} />}
    </>
  )
}

function SectionModal({ documentId, section, onClose }) {
  const [text, setText] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    api.getSection(documentId, section.id).then((s) => setText(s.text)).catch(setError)
  }, [documentId, section.id])

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-label={section.label} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h3>{section.label}</h3>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>Close</button>
        </div>
        <div className="modal-body">
          {error ? <p className="error">{error.message}</p> : text === null ? <p className="muted">Loading…</p> : <p className="section-text">{text}</p>}
        </div>
      </div>
    </div>
  )
}
