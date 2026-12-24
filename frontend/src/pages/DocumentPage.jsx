import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import Badge from '../components/Badge'
import MasteryBar from '../components/MasteryBar'
import ProcessingPanel from '../components/ProcessingPanel'
import { ScoreTrend, StatBars, TopicHeatmap } from '../components/ProgressCharts'
import ReadingReport from '../components/ReadingReport'
import SectionLinks from '../components/SectionLinks'
import Workflow from '../components/Workflow'
import { formatDate, percent, PLAN_SOURCES, TREND_ICONS } from '../format'
import { useApi, usePolling } from '../useApi'

const TABS = [
  ['overview', 'Overview'],
  ['topics', 'Topics'],
  ['report', 'Performance report'],
  ['history', 'Quiz history'],
]

export default function DocumentPage() {
  const { id } = useParams()
  const { data: doc, error, loading, reload, setData } = useApi(() => api.getDocument(id), [id])
  usePolling(doc?.status === 'processing', reload)

  if (loading && !doc) return <div className="skeleton tall" />
  if (error) return <p className="error">{error.message}</p>

  return (
    <>
      <Crumbs doc={doc} />
      {doc.status === 'ready' ? <ReadyDocument doc={doc} /> : (
        <>
          <DocHeader doc={doc} />
          <Workflow current={1} />
          <ProcessingPanel doc={doc} onRetried={setData} />
        </>
      )}
    </>
  )
}

function Crumbs({ doc }) {
  return (
    <nav className="crumbs no-print" aria-label="Breadcrumb">
      <Link to="/">Documents</Link><span aria-hidden="true">/</span><span>{doc.filename}</span>
    </nav>
  )
}

function DocHeader({ doc, children }) {
  return (
    <header className="doc-header">
      <div className="doc-header-main">
        <p className="meta">
          {doc.file_type.toUpperCase()}
          {doc.document_type && ` · ${doc.document_type}`}
          {doc.language && ` · ${doc.language.toUpperCase()}`}
          {` · uploaded ${formatDate(doc.created_at)}`}
          {doc.status === 'ready' && ` · ${doc.num_sections} ${doc.file_type === 'pdf' ? 'pages with text' : 'sections'}`}
        </p>
        <h1>{doc.filename}</h1>
        {doc.summary && <p className="lead">{doc.summary}</p>}
      </div>
      {children}
    </header>
  )
}

// Which step of the proposal workflow the student is on.
function workflowStep(doc) {
  const completed = doc.quizzes.some((q) => q.status === 'completed')
  if (!completed) return 2 // topics found, first questions next
  if (doc.agent.goal_reached) return 7 // every step done
  if (doc.agent.active_quiz_id) return 6 // reassessment in progress
  return 5 // revise the weak topics, then reassess
}

function ReadyDocument({ doc }) {
  const [params, setParams] = useSearchParams()
  const tab = TABS.some(([key]) => key === params.get('tab')) ? params.get('tab') : 'overview'
  const completed = doc.quizzes.filter((q) => q.status === 'completed')
  const overall = doc.topics.some((t) => t.mastery !== null)
    ? doc.topics.reduce((sum, t) => sum + (t.mastery ?? 0), 0) / doc.topics.length
    : null

  return (
    <>
      <DocHeader doc={doc}>
        <div className="doc-score">
          <span className="doc-score-value">{percent(overall)}</span>
          <span className="muted small">overall mastery<br />goal {percent(doc.agent.mastery_threshold)} per topic</span>
        </div>
      </DocHeader>

      <Workflow current={workflowStep(doc)} />

      <NextStep doc={doc} />

      <dl className="figures">
        <div><dt>Topics mastered</dt><dd>{doc.agent.mastered_topics} / {doc.agent.total_topics}</dd></div>
        <div><dt>Quizzes taken</dt><dd>{completed.length}</dd></div>
        <div><dt>Questions answered</dt><dd>{doc.stats.answered}</dd></div>
        <div><dt>Average score</dt><dd>{percent(doc.stats.score)}</dd></div>
      </dl>

      <nav className="tabs no-print" role="tablist">
        {TABS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key}
                  className={`tab ${tab === key ? 'active' : ''}`} onClick={() => setParams({ tab: key }, { replace: true })}>
            {label}
          </button>
        ))}
      </nav>

      {tab === 'overview' && <Overview doc={doc} />}
      {tab === 'topics' && <TopicList doc={doc} />}
      {tab === 'report' && <PerformanceReport doc={doc} />}
      {tab === 'history' && <History doc={doc} />}
    </>
  )
}

// What the agent suggests next, and the button that does it.
function NextStep({ doc }) {
  const navigate = useNavigate()
  const { agent } = doc
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState(null)

  const label = agent.active_quiz_id
    ? 'Continue quiz'
    : doc.quizzes.length === 0
      ? 'Start first quiz'
      : agent.goal_reached
        ? 'Take a review quiz'
        : 'Start reassessment'

  const start = async () => {
    if (agent.active_quiz_id) return navigate(`/quizzes/${agent.active_quiz_id}`)
    setStarting(true)
    setError(null)
    try {
      const quiz = await api.startQuiz(doc.id)
      navigate(`/quizzes/${quiz.id}`)
    } catch (e) {
      setError(e)
      setStarting(false)
    }
  }

  return (
    <section className={`next-step ${agent.goal_reached ? 'reached' : ''}`}>
      <div className="next-step-text">
        <p className="label">{agent.goal_reached ? 'Goal reached' : 'Next step'}</p>
        <p className="next-step-main">{agent.next_step}</p>
        <p className="muted small">{agent.goal_reached ? 'Every topic meets the mastery goal.' : agent.goal}</p>
      </div>
      <div className="next-step-action">
        <button type="button" className="btn btn-primary" onClick={start} disabled={starting}>
          {starting ? <><span className="spinner small light" /> Preparing questions…</> : label}
        </button>
        {error && <p className="error small">{error.message}</p>}
      </div>
    </section>
  )
}

function Overview({ doc }) {
  const taken = doc.quizzes.some((q) => q.status === 'completed')
  const toRevise = doc.topics
    .filter((t) => t.status === 'weak')
    .sort((a, b) => (a.mastery ?? 0) - (b.mastery ?? 0))

  return (
    <>
      {taken && (
        <section className="section">
          <h2>Topics to revise</h2>
          {toRevise.length === 0 ? (
            <p className="empty">No weak topics. Every assessed topic meets the goal.</p>
          ) : (
            <ul className="plain-list">
              {toRevise.map((t) => (
                <li key={t.id} className="revise-item">
                  <div className="row-between">
                    <strong>{t.name}</strong>
                    <MasteryBar value={t.mastery} goal={doc.agent.mastery_threshold} />
                  </div>
                  <SectionLinks documentId={doc.id} sections={t.sections} label="Re-read" />
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      <ReadingReport doc={doc} />
    </>
  )
}

function TopicList({ doc }) {
  return (
    <ul className="plain-list">
      {doc.topics.map((t) => (
        <li key={t.id} className="topic-item">
          <div className="row-between">
            <div>
              <h3>{t.name} <Badge kind={t.status} /></h3>
              <p className="muted small">
                Importance {t.importance}/3 ·{' '}
                {t.times_assessed === 0
                  ? 'not assessed yet'
                  : `assessed ${t.times_assessed}× · last score ${percent(t.last_score)} ${TREND_ICONS[t.trend]}`}
              </p>
            </div>
            <MasteryBar value={t.mastery} goal={doc.agent.mastery_threshold} />
          </div>
          <p>{t.description}</p>
          {t.key_points.length > 0 && (
            <details>
              <summary>Key points ({t.key_points.length})</summary>
              <ol className="tips">{t.key_points.map((point, i) => <li key={i}>{point}</li>)}</ol>
            </details>
          )}
          <SectionLinks documentId={doc.id} sections={t.sections} label="Found in" />
        </li>
      ))}
    </ul>
  )
}

// The topic-based performance report promised in the proposal.
function PerformanceReport({ doc }) {
  const completed = doc.quizzes.filter((q) => q.status === 'completed')
  if (completed.length === 0) {
    return <p className="empty">The report fills in after your first quiz.</p>
  }
  const strong = doc.topics.filter((t) => t.status === 'mastered')
  const weak = doc.topics.filter((t) => t.status === 'weak')
  return (
    <div className="report">
      <div className="row-between no-print">
        <p className="muted small">Strong and weak topics, and how your scores changed from round to round.</p>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => window.print()}>Print / save as PDF</button>
      </div>

      <div className="two-col section">
        <section>
          <h2>Strong topics</h2>
          {strong.length ? <ul className="score-list">{strong.map((t) => <li key={t.id}><span>{t.name}</span><span>{percent(t.mastery)}</span></li>)}</ul>
            : <p className="muted small">None yet.</p>}
        </section>
        <section>
          <h2>Weak topics</h2>
          {weak.length ? <ul className="score-list">{weak.map((t) => <li key={t.id}><span>{t.name}</span><span>{percent(t.mastery)}</span></li>)}</ul>
            : <p className="muted small">None. Every assessed topic meets the goal.</p>}
        </section>
      </div>

      <section className="section">
        <h2>Score per round</h2>
        <ScoreTrend quizzes={doc.quizzes} goal={doc.agent.mastery_threshold} />
      </section>
      <section className="section">
        <h2>Topic scores per round</h2>
        <TopicHeatmap topics={doc.topics} quizzes={doc.quizzes} goal={doc.agent.mastery_threshold} />
      </section>
      <div className="three-col section">
        <section><h3>By question type</h3><StatBars groups={doc.stats.by_type} /></section>
        <section><h3>By difficulty</h3><StatBars groups={doc.stats.by_difficulty} /></section>
        <section><h3>By thinking skill</h3><StatBars groups={doc.stats.by_style} /></section>
      </div>
    </div>
  )
}

function History({ doc }) {
  if (doc.quizzes.length === 0) return <p className="empty">No quizzes yet.</p>
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr><th>Round</th><th>Type</th><th className="num">Questions</th><th>Date</th><th className="num">Score</th></tr>
        </thead>
        <tbody>
          {[...doc.quizzes].reverse().map((q) => (
            <tr key={q.id}>
              <td><Link to={`/quizzes/${q.id}`}>Round {q.round}</Link></td>
              <td className="muted" title={PLAN_SOURCES[q.plan_source] ?? q.plan_source}>{q.round === 1 ? 'Diagnostic' : 'Reassessment'}</td>
              <td className="num">{q.num_questions}</td>
              <td className="muted">{formatDate(q.created_at)}</td>
              <td className="num">{q.status === 'completed' ? <strong>{percent(q.score)}</strong> : <Link to={`/quizzes/${q.id}`}>In progress</Link>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
