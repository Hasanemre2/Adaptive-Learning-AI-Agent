export const percent = (value) => (value === null || value === undefined ? '-' : `${Math.round(value * 100)}%`)

export const formatDate = (iso) =>
  new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

export const STATUS_LABELS = {
  not_assessed: 'Not assessed',
  weak: 'Needs work',
  mastered: 'Mastered',
  strong: 'Strong',
}

export const TREND_ICONS = { up: '↑', down: '↓', flat: '→', new: '' }

export const PLAN_SOURCES = {
  diagnostic: 'Diagnostic: covers every topic',
  llm: 'Chosen by the agent (LLM planner)',
  rules: 'Chosen by the agent (rule-based planner)',
}

// What the agent is doing while a document is being processed
export const STAGES = [
  ['reading', 'Reading text, tables and headings'],
  ['transcribing', 'Reading scanned pages (only if there are any)'],
  ['analyzing', 'Finding key topics'],
]

export const TYPE_LABELS = {
  multiple_choice: 'Multiple choice',
  true_false: 'True / false',
  short_answer: 'Short answer',
}

// What kind of thinking a question tests (backend: app/agent/variety.py)
export const STYLE_LABELS = {
  recall: 'Recall',
  explain: 'Explain',
  apply: 'Apply',
  compare: 'Compare',
  cause_effect: 'Cause & effect',
  misconception: 'Misconception',
  process: 'Process',
}

export const DIFFICULTY_LABELS = { easy: 'Easy', medium: 'Medium', hard: 'Hard' }

export const isChoice = (q) => q.type === 'multiple_choice' || q.type === 'true_false'
