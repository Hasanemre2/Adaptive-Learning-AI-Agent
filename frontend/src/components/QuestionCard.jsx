import { DIFFICULTY_LABELS, isChoice, STYLE_LABELS, TYPE_LABELS } from '../format'

const LETTERS = 'ABCDEFGH'

// One question while the quiz is in progress.
export default function QuestionCard({ question, value, onChange, large = false }) {
  const answered = isChoice(question) ? value?.selected_option !== undefined : Boolean(value?.answer?.trim())
  return (
    <article id={`question-${question.position}`} className={`question ${large ? 'large' : ''} ${answered ? 'is-answered' : ''}`}>
      <QuestionHeader question={question} />
      {isChoice(question) ? (
        <div className={`options ${question.type === 'true_false' ? 'options-inline' : ''}`}>
          {question.options.map((option, i) => (
            <label key={i} className={`option ${value?.selected_option === i ? 'selected' : ''}`}>
              <input
                type="radio"
                name={`q-${question.id}`}
                checked={value?.selected_option === i}
                onChange={() => onChange({ selected_option: i })}
              />
              {question.type === 'multiple_choice' && <span className="option-letter">{LETTERS[i]}</span>}
              <span>{option}</span>
            </label>
          ))}
        </div>
      ) : (
        <textarea
          rows={large ? 6 : 4}
          autoFocus={large}
          placeholder="Write your answer in 1-3 sentences…"
          value={value?.answer ?? ''}
          onChange={(e) => onChange({ answer: e.target.value })}
        />
      )}
    </article>
  )
}

export function QuestionHeader({ question }) {
  return (
    <>
      <p className="question-meta">
        <span className="question-number">Question {question.position}</span>
        {[
          question.topic_name,
          DIFFICULTY_LABELS[question.difficulty] ?? question.difficulty,
          question.style && (STYLE_LABELS[question.style] ?? question.style),
          TYPE_LABELS[question.type] ?? question.type,
        ].filter(Boolean).join(' · ')}
      </p>
      <p className="question-text">{question.question}</p>
    </>
  )
}

export { LETTERS }
