import { STATUS_LABELS } from '../format'

export default function Badge({ kind, children }) {
  return <span className={`badge badge-${kind}`}>{children ?? STATUS_LABELS[kind] ?? kind}</span>
}
