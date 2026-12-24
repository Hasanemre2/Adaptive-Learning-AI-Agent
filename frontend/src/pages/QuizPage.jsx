import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import Badge from '../components/Badge'
import Icon from '../components/Icon'
import Workflow from '../components/Workflow'
import QuestionCard from '../components/QuestionCard'
import QuizResults from '../components/QuizResults'
import { isChoice, percent, PLAN_SOURCES } from '../format'
import { useApi } from '../useApi'

export default function QuizPage() {
  const { id } = useParams()
  const { data: quiz, error, loading, setData } = useApi(() => api.getQuiz(id), [id])

  if (loading) return <div className="skeleton tall" />
  if (error) return <p className="error">{error.message}</p>

  const done = quiz.status === 'completed'
  return (
    <>
      <nav className="crumbs" aria-label="Breadcrumb">
        <Link to="/">Documents</Link><span aria-hidden="true">/</span>
        <Link to={`/documents/${quiz.document_id}`}>{quiz.document_name}</Link><span aria-hidden="true">/</span>
        <span>Round {quiz.round}</span>
      </nav>
      <header className="page-header">
        <p className="meta">{quiz.round === 1 ? 'Diagnostic quiz' : 'Reassessment'} · round {quiz.round} · {quiz.questions.length} questions</p>
        <h1>{done ? 'Results' : 'Answer the questions'}</h1>
        <Workflow current={done ? 5 : quiz.round === 1 ? 3 : 6} />
      </header>
      <AgentDecision quiz={quiz} />
      {quiz.status === 'completed' ? <QuizResults quiz={quiz} /> : <QuizForm quiz={quiz} onSubmitted={setData} />}
    </>
  )
}

// Why the agent chose these questions: the strategy and, per topic, how many, how hard and why.
function AgentDecision({ quiz }) {
  return (
    <details className="decision">
      <summary>
        <span className="decision-title">Why these questions?</span>
        <span className="muted small">{PLAN_SOURCES[quiz.plan_source]}</span>
      </summary>
      <p>{quiz.strategy}</p>
      {quiz.plan.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr><th>Topic</th><th className="num">Mastery before</th><th className="num">Questions</th><th>Difficulty</th><th>Reason</th></tr>
            </thead>
            <tbody>
              {quiz.plan.map((p) => (
                <tr key={p.topic_id}>
                  <td>{p.topic_name}</td>
                  <td className="num">{percent(p.mastery)}</td>
                  <td className="num">{p.num_questions}</td>
                  <td><Badge kind={`difficulty-${p.difficulty}`}>{p.difficulty}</Badge></td>
                  <td className="muted small">{p.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  )
}

function QuizForm({ quiz, onSubmitted }) {
  const storageKey = `quiz-${quiz.id}-answers`
  const [answers, setAnswers] = useState(() => JSON.parse(sessionStorage.getItem(storageKey) || '{}'))
  const [index, setIndex] = useState(0)
  const [showAll, setShowAll] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState(null)
  const questions = quiz.questions
  const total = questions.length
  const question = questions[index]

  // Keep answers if the page is reloaded before submitting.
  useEffect(() => sessionStorage.setItem(storageKey, JSON.stringify(answers)), [answers, storageKey])

  const isAnswered = (q) =>
    isChoice(q) ? answers[q.id]?.selected_option !== undefined : Boolean(answers[q.id]?.answer?.trim())
  const answered = questions.filter(isAnswered).length
  const setAnswer = useCallback((q, value) => setAnswers((a) => ({ ...a, [q.id]: value })), [])
  const go = useCallback((i) => setIndex(Math.max(0, Math.min(total - 1, i))), [total])

  // Keyboard: A-D or 1-4 choose an option, arrows move between questions.
  useEffect(() => {
    if (showAll) return undefined
    const onKey = (e) => {
      if (e.target.tagName === 'TEXTAREA' || e.metaKey || e.ctrlKey || e.altKey) return
      if (e.key === 'ArrowRight') go(index + 1)
      else if (e.key === 'ArrowLeft') go(index - 1)
      else if (isChoice(question)) {
        const key = e.key.toLowerCase()
        const option = '1234'.includes(key) ? Number(key) - 1 : 'abcd'.indexOf(key)
        if (option >= 0 && option < question.options.length) setAnswer(question, { selected_option: option })
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [showAll, index, question, go, setAnswer])

  const submit = async () => {
    const unanswered = total - answered
    if (unanswered > 0 && !window.confirm(`${unanswered} question(s) are unanswered and will score 0. Submit anyway?`)) return
    setSubmitting(true)
    setError(null)
    try {
      const payload = questions.map((q) => ({ question_id: q.id, ...answers[q.id] }))
      const result = await api.submitQuiz(quiz.id, payload)
      sessionStorage.removeItem(storageKey)
      onSubmitted(result)
      window.dispatchEvent(new Event('documents-changed'))
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (err) {
      setError(err)
      setSubmitting(false)
    }
  }

  if (submitting) {
    return (
      <section className="status" aria-live="polite">
        <span className="spinner" />
        <div>
          <p><strong>Evaluating your answers…</strong></p>
          <p className="muted small">The agent grades each answer, detects weak topics and picks the pages to revise.</p>
        </div>
      </section>
    )
  }

  return (
    <div className="quiz">
      <div className="quiz-top">
        <div className="quiz-progress">
          <span className="small">Question {showAll ? '–' : index + 1} of {total} · {answered} answered</span>
          <div className="progress-track"><div className="progress-fill" style={{ width: `${(answered / total) * 100}%` }} /></div>
        </div>
        <div className="quiz-dots" aria-label="Questions">
          {questions.map((q, i) => (
            <button key={q.id} type="button" title={`Question ${i + 1}: ${q.topic_name}`}
                    aria-label={`Question ${i + 1}${isAnswered(q) ? ', answered' : ''}`}
                    className={`nav-dot ${isAnswered(q) ? 'done' : ''} ${!showAll && i === index ? 'current' : ''}`}
                    onClick={() => { setShowAll(false); go(i) }}>
              {i + 1}
            </button>
          ))}
        </div>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowAll((v) => !v)}>
          {showAll ? 'One at a time' : 'Show all'}
        </button>
      </div>

      {showAll ? (
        questions.map((q) => (
          <QuestionCard key={q.id} question={q} value={answers[q.id]} onChange={(v) => setAnswer(q, v)} />
        ))
      ) : (
        <>
          <QuestionCard key={question.id} question={question} value={answers[question.id]} onChange={(v) => setAnswer(question, v)} large />
          <div className="quiz-nav-buttons">
            <button type="button" className="btn btn-ghost" onClick={() => go(index - 1)} disabled={index === 0}>
              <Icon name="arrowLeft" size={14} /> Previous
            </button>
            <span className="muted small kbd-hint">
              {isChoice(question) ? <>Keys <kbd>A</kbd>–<kbd>{'ABCD'[question.options.length - 1]}</kbd> choose · </> : null}
              <kbd>←</kbd> <kbd>→</kbd> move
            </span>
            {index < total - 1 ? (
              <button type="button" className="btn btn-primary" onClick={() => go(index + 1)}>
                Next <Icon name="arrowRight" size={14} />
              </button>
            ) : (
              <button type="button" className="btn btn-primary" onClick={submit}>Submit answers</button>
            )}
          </div>
        </>
      )}

      <div className="submit-bar">
        <span className="muted small">
          {answered === total ? 'All questions answered.' : `${total - answered} of ${total} questions unanswered`}
        </span>
        <button type="button" className={`btn ${answered === total ? 'btn-primary' : 'btn-ghost'}`} onClick={submit}>
          Submit answers
        </button>
      </div>
      {error && <p className="error">{error.message}</p>}
    </div>
  )
}
