import { percent } from '../format'

// A 0..1 value as a ring; the number in the middle is the label, the ring only reinforces it.
export default function Ring({ value, size = 84, stroke = 8, goal = 0.75, label }) {
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const level = value === null || value === undefined ? 'none' : value >= goal ? 'good' : value >= 0.4 ? 'mid' : 'low'
  return (
    <div className="ring" style={{ width: size, height: size }} role="img" aria-label={`${label ?? 'Score'} ${percent(value)}`}>
      <svg viewBox={`0 0 ${size} ${size}`} width={size} height={size}>
        <circle cx={size / 2} cy={size / 2} r={r} className="ring-track" strokeWidth={stroke} />
        <circle cx={size / 2} cy={size / 2} r={r} className={`ring-fill ${level}`} strokeWidth={stroke}
                strokeDasharray={`${(value ?? 0) * c} ${c}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      </svg>
      {size >= 48 && <span style={{ fontSize: size * 0.24 }}>{percent(value)}</span>}
    </div>
  )
}
