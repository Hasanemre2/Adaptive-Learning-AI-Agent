import { useState } from 'react'
import { DIFFICULTY_LABELS, percent, STYLE_LABELS, TYPE_LABELS } from '../format'

// Score of every completed quiz, with the mastery goal as a reference line.
export function ScoreTrend({ quizzes, goal }) {
  const [hover, setHover] = useState(null)
  const done = quizzes.filter((q) => q.status === 'completed')
  if (done.length === 0) return <p className="muted">Finish a quiz to see your progress.</p>

  const W = 900, H = 230, left = 40, right = 16, top = 12, bottom = 28
  const x = (i) => (done.length === 1 ? (left + W - right) / 2 : left + (i * (W - left - right)) / (done.length - 1))
  const y = (v) => top + (1 - v) * (H - top - bottom)
  const path = done.map((q, i) => `${i ? 'L' : 'M'}${x(i)},${y(q.score)}`).join(' ')

  return (
    <div className="chart" onMouseLeave={() => setHover(null)}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Quiz score per round">
        {[0, 0.5, 1].map((v) => (
          <g key={v}>
            <line x1={left} x2={W - right} y1={y(v)} y2={y(v)} className="grid" />
            <text x={left - 8} y={y(v) + 4} className="axis" textAnchor="end">{v * 100}%</text>
          </g>
        ))}
        <line x1={left} x2={W - right} y1={y(goal)} y2={y(goal)} className="goal-line" />
        <text x={W - right} y={y(goal) - 6} className="axis" textAnchor="end">goal {percent(goal)}</text>
        <path d={path} className="series-line" />
        {done.map((q, i) => (
          <g key={q.id}>
            <text x={x(i)} y={H - 8} className="axis" textAnchor="middle">R{q.round}</text>
            <circle cx={x(i)} cy={y(q.score)} r={hover === i ? 6 : 4.5} className="series-dot" />
            <rect x={x(i) - 20} y={top} width={40} height={H - top - bottom} fill="transparent"
                  onMouseEnter={() => setHover(i)} />
          </g>
        ))}
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={top} y2={H - bottom} className="crosshair" />}
      </svg>
      {hover !== null && (
        <div className="tooltip" style={{ left: `${(x(hover) / W) * 100}%`, top: `${(y(done[hover].score) / H) * 100}%` }}>
          <strong>Round {done[hover].round}</strong>
          <span>Score {percent(done[hover].score)}</span>
          <span className="muted">{done[hover].num_questions} questions</span>
        </div>
      )}
    </div>
  )
}

// Topic x round table: each cell is the topic's score in that quiz (blank = not tested).
export function TopicHeatmap({ topics, quizzes, goal }) {
  const done = quizzes.filter((q) => q.status === 'completed')
  if (done.length === 0) return null
  const cell = (quiz, topicId) => quiz.topic_scores.find((s) => s.topic_id === topicId)?.score
  return (
    <div className="table-wrap">
      <table className="table heatmap">
        <thead>
          <tr>
            <th>Topic</th>
            {done.map((q) => <th key={q.id} className="num">R{q.round}</th>)}
            <th className="num">Mastery</th>
          </tr>
        </thead>
        <tbody>
          {topics.map((t) => (
            <tr key={t.id}>
              <td>{t.name}</td>
              {done.map((q) => {
                const v = cell(q, t.id)
                return (
                  <td key={q.id} className="num">
                    {v === undefined ? <span className="muted">·</span> : (
                      <span className="heat" style={{ '--v': v }} title={`${t.name}, round ${q.round}: ${percent(v)}`}>
                        {percent(v)}
                      </span>
                    )}
                  </td>
                )
              })}
              <td className="num"><strong className={t.mastery >= goal ? 'text-good' : ''}>{percent(t.mastery)}</strong></td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">Darker cells mean higher scores. A dot means the topic was not in that quiz.</p>
    </div>
  )
}

const GROUP_LABELS = { ...TYPE_LABELS, ...DIFFICULTY_LABELS, ...STYLE_LABELS }

// Average score per group (question type, difficulty or style).
export function StatBars({ groups }) {
  if (!groups.length) return <p className="muted small">No data yet.</p>
  return (
    <div className="stat-bars">
      {groups.map((g) => (
        <div key={g.key} className="stat-bar" title={`${GROUP_LABELS[g.key] ?? g.key}: ${percent(g.score)} over ${g.answered} questions`}>
          <span className="stat-bar-label">{GROUP_LABELS[g.key] ?? g.key}</span>
          <div className="stat-bar-track"><div className="stat-bar-fill" style={{ width: `${g.score * 100}%` }} /></div>
          <span className="stat-bar-value">{percent(g.score)}</span>
          <span className="muted small stat-bar-n">n={g.answered}</span>
        </div>
      ))}
    </div>
  )
}
