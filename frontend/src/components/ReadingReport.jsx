import SectionLinks from './SectionLinks'

const count = (n, noun) => `${n.toLocaleString()} ${noun}${n === 1 ? '' : 's'}`

// What the agent could and could not read, so the student knows what the quizzes are based on.
export default function ReadingReport({ doc }) {
  const { report } = doc
  if (!report) return null
  const facts = [
    report.pages !== null && count(report.pages, 'page'),
    count(report.words, 'word'),
    report.tables > 0 && count(report.tables, 'table'),
    report.transcribed_pages.length > 0 && `${count(report.transcribed_pages.length, 'scanned page')} transcribed`,
  ].filter(Boolean)

  return (
    <section className="section">
      <h2>Content analysis</h2>
      <p className="muted">The agent read {facts.join(', ')} and grouped them into {doc.topics.length} topics.</p>
      {report.warnings.map((warning, i) => <p key={i} className="warning">{warning}</p>)}
      {report.unused_sections.length > 0 && (
        <details>
          <summary className="muted small">
            {report.unused_sections.length} of {doc.num_sections} sections are not part of any topic
          </summary>
          <SectionLinks documentId={doc.id} sections={report.unused_sections} />
        </details>
      )}
    </section>
  )
}
