import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { isChoice, percent } from '../format'
import Ring from './Ring'
import Badge from './Badge'
import MasteryBar from './MasteryBar'
import { LETTERS, QuestionHeader } from './QuestionCard'
import SectionLinks from './SectionLinks'

const VERDICTS = { correct: 'Correct', partially_correct: 'Partly correct', incorrect: 'Incorrect' }

export default function QuizResults({ quiz }) {
  const navigate = useNavigate()
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState(null)

  const startNext = async () => {
    setStarting(true)
    setError(null)
    try {
      const next = await api.startQuiz(quiz.document_id)
      navigate(`/quizzes/${next.id}`)
    } catch (e) {
      setError(e)
      setStarting(false)
    }
  }

  return (
    <>
      <section className="result-summary">
        <Ring value={quiz.score} size={88} stroke={6} goal={quiz.mastery_threshold} label="Score" />
        <div>
          <p className="label">Answer evaluation · round {quiz.round}</p>
          <p>{quiz.overall_feedback}</p>
          <p className="muted small">
            {quiz.questions.filter((q) => q.verdict === 'correct').length} correct ·{' '}
            {quiz.questions.filter((q) => q.verdict === 'partially_correct').length} partly correct ·{' '}
            {quiz.questions.filter((q) => q.verdict === 'incorrect').length} incorrect
          </p>
        </div>
      </section>

      <section className="section">
        <h2>Topic performance</h2>
        <ul className="plain-list">
          {quiz.topic_results.map((t) => (
            <li key={t.topic_id} className="topic-result">
              <span className="topic-result-name">{t.name}</span>
              <Badge kind={t.status} />
              <MasteryBar value={t.score} goal={quiz.mastery_threshold} />
            </li>
          ))}
        </ul>
      </section>

      <section className="section">
        <h2>Weak topics and what to revise</h2>
        {quiz.recommendations.length === 0 ? (
          <p className="empty">No weak topics in this quiz. Nothing to revise.</p>
        ) : (
          quiz.recommendations.map((r) => (
            <article key={r.topic_id} className={`recommendation priority-${r.priority}`}>
              <div className="recommendation-header">
                <h3>{r.topic_name}</h3>
                <Badge kind={`priority-${r.priority}`}>{r.priority} priority</Badge>
                <span className="muted small">scored {percent(r.score)}</span>
              </div>
              <p>{r.diagnosis}</p>
              <SectionLinks documentId={quiz.document_id} sections={r.sections} label="Re-read" />
              {r.study_tips.length > 0 && (
                <ul className="tips">
                  {r.study_tips.map((tip, i) => <li key={i}>{tip}</li>)}
                </ul>
              )}
            </article>
          ))
        )}
        <div className="actions">
          <button type="button" className="btn btn-primary" onClick={startNext} disabled={starting}>
            {starting ? <><span className="spinner small light" /> Preparing questions…</> : 'Start reassessment'}
          </button>
          <Link className="btn btn-ghost" to={`/documents/${quiz.document_id}`}>Back to document</Link>
        </div>
        {error && <p className="error">{error.message}</p>}
      </section>

      <section className="section">
        <h2>Your answers</h2>
        {quiz.questions.map((q) => <ReviewedQuestion key={q.id} question={q} documentId={quiz.document_id} />)}
      </section>
    </>
  )
}

function ReviewedQuestion({ question: q, documentId }) {
  return (
    <article className={`question reviewed verdict-${q.verdict}`}>
      <QuestionHeader question={q} />
      {isChoice(q) ? (
        <div className="options">
          {q.options.map((option, i) => {
            const state = i === q.correct_option ? 'right' : i === q.selected_option ? 'wrong' : ''
            return (
              <div key={i} className={`option ${state}`}>
                {q.type === 'multiple_choice' && <span className="option-letter">{LETTERS[i]}</span>}
                <span>{option}</span>
                {i === q.selected_option && <span className="small muted">your answer</span>}
              </div>
            )
          })}
        </div>
      ) : (
        <div className="answer-compare">
          <p><span className="label">Your answer</span>{q.student_answer || <em className="muted">No answer</em>}</p>
          <p><span className="label">Model answer</span>{q.reference_answer}</p>
        </div>
      )}
      <div className="feedback">
        <strong className={`verdict verdict-text-${q.verdict}`}>{VERDICTS[q.verdict]} · {percent(q.score)}</strong>
        <p>{q.feedback}</p>
        {q.explanation && <p className="muted">{q.explanation}</p>}
        {q.key_point && <p className="small key-point"><span className="label">Key point tested</span>{q.key_point}</p>}
        <SectionLinks documentId={documentId} sections={q.sections} label="Source" />
      </div>
    </article>
  )
}
