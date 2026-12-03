import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'

import * as f from './fixtures'

/** Default API responses; a test overrides one with `server.use(...)` to cover another state. */
export const handlers = [
  http.get('*/api/v1/dashboard/summary', () => HttpResponse.json(f.dashboard)),
  http.get('*/api/v1/pipeline/summary', () => HttpResponse.json(f.pipeline)),
  http.get('*/api/v1/ai/status', () => HttpResponse.json(f.aiStatus)),
  http.get('*/api/v1/users', () => HttpResponse.json([f.manager, f.rep])),

  http.get('*/api/v1/leads', () => HttpResponse.json(f.page([f.leadListItem]))),
  http.get('*/api/v1/leads/:leadId/scores', () => HttpResponse.json([f.leadScore])),
  http.get('*/api/v1/leads/:leadId', () => HttpResponse.json(f.leadDetail)),

  // Literal company paths first, so they aren't captured by `:companyId`.
  http.get('*/api/v1/companies/facets', () =>
    HttpResponse.json({ industries: ['Logistics & Supply Chain'], countries: ['Germany'] }),
  ),
  http.get('*/api/v1/companies/semantic-search', () =>
    HttpResponse.json({ mode: 'lexical', notice: null, items: [{ ...f.companyListItem, similarity: null }] }),
  ),
  http.get('*/api/v1/companies', () => HttpResponse.json(f.page([f.companyListItem]))),
  http.get('*/api/v1/companies/:companyId', () => HttpResponse.json(f.company)),

  http.get('*/api/v1/outreach/drafts', () => HttpResponse.json(f.page([f.draft]))),
  http.get('*/api/v1/outreach/drafts/:draftId', () => HttpResponse.json(f.draft)),

  http.get('*/api/v1/follow-ups', () => HttpResponse.json(f.page([f.followUp]))),

  http.get('*/api/v1/approvals', () => HttpResponse.json(f.page([f.approval]))),
  http.get('*/api/v1/approvals/:requestId', () => HttpResponse.json(f.approval)),

  http.get('*/api/v1/agent/runs', () => HttpResponse.json(f.page([f.agentRun]))),
  http.get('*/api/v1/agent/runs/:runId/trace', () => HttpResponse.json(f.traceSteps)),
  http.get('*/api/v1/agent/runs/:runId', () => HttpResponse.json(f.agentRun)),

  http.get('*/api/v1/scoring/profiles', () => HttpResponse.json([f.profile])),

  http.get('*/api/v1/evaluations/runs', () => HttpResponse.json(f.page([f.evaluationRun]))),
  http.get('*/api/v1/evaluations/runs/:runId/results', () => HttpResponse.json(f.page([f.evaluationResult]))),
]

export const server = setupServer(...handlers)

/** The backend's error envelope, for tests of failure states. */
export function apiError(status: number, code: string, message: string, details: unknown = null) {
  return HttpResponse.json({ error: { code, message, details, request_id: 'req-test' } }, { status })
}
