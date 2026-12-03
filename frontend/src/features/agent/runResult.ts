import type { AgentRun, TraceStep } from '@/lib/api/types'

/** The graph's steps in execution order; `refine_search` only runs when a search comes up short. */
export const GRAPH_STEPS = [
  { node: 'understand_objective', label: 'Understand objective' },
  { node: 'search_candidates', label: 'Search CRM' },
  { node: 'refine_search', label: 'Refine search', optional: true },
  { node: 'enrich', label: 'Retrieve lead and company details' },
  { node: 'score', label: 'Score leads' },
  { node: 'analyze', label: 'Analyse and recommend' },
  { node: 'propose_actions', label: 'Propose actions' },
  { node: 'draft_outreach', label: 'Draft outreach' },
  { node: 'summarize', label: 'Summarise findings' },
] as const

export type StepState = 'done' | 'current' | 'pending' | 'skipped'

export function stepStates(run: AgentRun, trace: TraceStep[]): Record<string, StepState> {
  const completed = new Set(trace.filter((step) => step.kind === 'node' && step.status === 'ok').map((step) => step.node))
  const finished = !['queued', 'running'].includes(run.status)
  let currentAssigned = false
  const states: Record<string, StepState> = {}
  for (const step of GRAPH_STEPS) {
    if (completed.has(step.node)) {
      states[step.node] = 'done'
    } else if ('optional' in step && step.optional) {
      states[step.node] = 'skipped'
    } else if (!finished && !currentAssigned && run.status === 'running') {
      states[step.node] = 'current'
      currentAssigned = true
    } else {
      states[step.node] = finished ? 'skipped' : 'pending'
    }
  }
  return states
}

// The run result is stored as JSON by the worker (see backend `run_result`); these types
// describe that shape so the page doesn't have to treat it as untyped data.
export interface Recommendation {
  lead_id: string
  rationale: string
  next_action: 'outreach' | 'follow_up' | 'qualify' | 'nurture' | 'skip'
  follow_up_title?: string | null
  follow_up_due_in_days?: number | null
  name?: string | null
  company?: string | null
  score?: number | null
}

export interface RunSummary {
  summary: string
  key_findings?: string[]
  caveats?: string[]
}

export interface RunError {
  node: string
  error: string
  message: string
  lead_id?: string
}

export interface RunResult {
  summary: RunSummary | null
  recommendations: Recommendation[]
  proposal_ids: string[]
  draft_ids: string[]
  notes: string[]
  errors: RunError[]
}

export interface TargetProfile {
  interpretation?: string
  industries?: string[]
  countries?: string[]
  min_employees?: number | null
  max_employees?: number | null
  seniorities?: string[]
  title_keywords?: string[]
  stages?: string[]
  semantic_query?: string | null
  max_prospects?: number
  include_outreach?: boolean
  email_type?: string
}

export function parseResult(run: AgentRun): RunResult | null {
  if (!run.result) return null
  const raw = run.result as Partial<RunResult>
  return {
    summary: raw.summary ?? null,
    recommendations: raw.recommendations ?? [],
    proposal_ids: raw.proposal_ids ?? [],
    draft_ids: raw.draft_ids ?? [],
    notes: raw.notes ?? [],
    errors: raw.errors ?? [],
  }
}
