// The agent workflow, step by step, exactly as written in the project proposal.
export const WORKFLOW = [
  'Document upload',
  'Content analysis',
  'Question generation',
  'Answer evaluation',
  'Weak topic detection',
  'Revision',
  'Reassessment',
]

// `current` is the index of the step the student is on; earlier steps show as done.
export default function Workflow({ current = -1 }) {
  return (
    <ol className="workflow" aria-label="Agent workflow">
      {WORKFLOW.map((name, i) => (
        <li key={name} className={i < current ? 'done' : i === current ? 'current' : ''} aria-current={i === current ? 'step' : undefined}>
          <span className="workflow-num">{i + 1}</span>
          <span className="workflow-name">{name}</span>
        </li>
      ))}
    </ol>
  )
}
