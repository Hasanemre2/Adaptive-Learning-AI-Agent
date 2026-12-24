import { percent } from '../format'

// Horizontal bar for a 0..1 score, with a tick at the mastery goal.
export default function MasteryBar({ value, goal }) {
  const level = value === null || value === undefined ? 'none' : goal && value >= goal ? 'good' : value >= 0.4 ? 'mid' : 'low'
  return (
    <div className="mastery">
      <div className="mastery-track">
        <div className={`mastery-fill ${level}`} style={{ width: `${Math.round((value ?? 0) * 100)}%` }} />
        {goal ? <div className="mastery-goal" style={{ left: `${goal * 100}%` }} title={`Goal ${percent(goal)}`} /> : null}
      </div>
      <span className="mastery-value">{percent(value)}</span>
    </div>
  )
}
