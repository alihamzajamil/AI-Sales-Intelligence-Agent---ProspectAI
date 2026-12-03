import { describe, expect, it } from 'vitest'

import { agentRun, traceSteps } from '@/test/fixtures'

import { parseResult, stepStates } from './runResult'

describe('stepStates', () => {
  it('marks completed nodes done and the next one current while running', () => {
    const states = stepStates({ ...agentRun, status: 'running' }, traceSteps)
    expect(states.understand_objective).toBe('done')
    expect(states.search_candidates).toBe('current')
    expect(states.refine_search).toBe('skipped')
    expect(states.summarize).toBe('pending')
  })

  it('marks steps that never ran as skipped once the run has ended', () => {
    const states = stepStates({ ...agentRun, status: 'failed' }, traceSteps)
    expect(states.understand_objective).toBe('done')
    expect(states.score).toBe('skipped')
    expect(Object.values(states)).not.toContain('current')
  })

  it('shows nothing as current while queued', () => {
    const states = stepStates({ ...agentRun, status: 'queued' }, [])
    expect(Object.values(states)).not.toContain('current')
  })
})

describe('parseResult', () => {
  it('returns null until the run has a result', () => {
    expect(parseResult({ ...agentRun, result: null })).toBeNull()
  })

  it('fills missing lists so the page can render partial results', () => {
    const result = parseResult({ ...agentRun, result: { summary: null } })
    expect(result).toEqual({ summary: null, recommendations: [], proposal_ids: [], draft_ids: [], notes: [], errors: [] })
  })
})
