import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import * as f from '@/test/fixtures'
import { renderApp } from '@/test/render'
import { apiError, server } from '@/test/server'

/** Waits for the lazily loaded page and asserts its heading. */
async function heading(name: string) {
  return screen.findByRole('heading', { level: 1, name })
}

describe('page smoke tests', () => {
  it('dashboard shows KPIs, pipeline and AI activity', async () => {
    renderApp('/')
    await heading('Dashboard')
    expect(await screen.findByText('394')).toBeInTheDocument()
    expect(screen.getByText('70.1')).toBeInTheDocument()
    expect(screen.getByText('13 overdue')).toBeInTheDocument()
    expect(await screen.findByText('Sales pipeline')).toBeInTheDocument()
    expect(screen.getByText(f.agentRun.objective)).toBeInTheDocument()
  })

  it('leads list shows the lead, company and score', async () => {
    renderApp('/leads')
    await heading('Leads')
    expect(await screen.findByRole('link', { name: 'Hanna Vogel' })).toHaveAttribute('href', '/leads/l-1')
    expect(screen.getAllByText('Northwind Freight').length).toBeGreaterThan(0)
  })

  it('lead detail shows score breakdown, contact and stage history', async () => {
    renderApp('/leads/l-1')
    await heading('Hanna Vogel')
    expect(await screen.findByText(f.leadScore.reasoning)).toBeInTheDocument()
    expect(screen.getByText('Industry fit')).toBeInTheDocument()
    expect(screen.getByText('Stage history')).toBeInTheDocument()
    expect(screen.getByText(f.leadDetail.email)).toBeInTheDocument()
  })

  it('companies list and company detail render', async () => {
    renderApp('/companies')
    await heading('Companies')
    expect(await screen.findByRole('link', { name: 'Northwind Freight' })).toBeInTheDocument()
  })

  it('company detail shows profile and dataset insights', async () => {
    renderApp('/companies/c-1')
    await heading('Northwind Freight')
    expect(screen.getByText(f.company.dataset_insights[0]!.content)).toBeInTheDocument()
    expect(screen.getByText('Related leads')).toBeInTheDocument()
  })

  it('outreach lists drafts', async () => {
    renderApp('/outreach')
    await heading('Outreach')
    expect(await screen.findByText(f.draft.subject)).toBeInTheDocument()
  })

  it('outreach opens a draft with its grounding report', async () => {
    renderApp('/outreach?draft=d-1')
    await heading('Outreach')
    expect(await screen.findByDisplayValue(f.draft.subject)).toBeInTheDocument()
    expect(screen.getByText('Personalisation')).toBeInTheDocument()
  })

  it('pipeline shows every stage column', async () => {
    renderApp('/pipeline')
    await heading('Sales pipeline')
    expect(await screen.findAllByText('Hanna Vogel')).not.toHaveLength(0)
    for (const stage of ['New', 'Qualified', 'Contacted', 'Won', 'Lost']) {
      expect(screen.getAllByText(stage).length).toBeGreaterThan(0)
    }
  })

  it('follow-ups lists tasks with their overdue state', async () => {
    renderApp('/follow-ups')
    await heading('Follow-ups')
    expect(await screen.findByText(f.followUp.title)).toBeInTheDocument()
    expect(screen.getByText(/· overdue/)).toHaveClass('text-destructive')
  })

  it('approval center lists pending requests', async () => {
    renderApp('/approvals')
    await heading('Approval center')
    expect(await screen.findByText(f.approval.explanation)).toBeInTheDocument()
  })

  it('evaluation shows strategy comparison and per-item results', async () => {
    renderApp('/evaluation')
    await heading('Evaluation')
    expect(await screen.findByText('Rules baseline')).toBeInTheDocument()
    expect(screen.getByText('45.9%')).toBeInTheDocument()
    expect(screen.getByText('Genuine need for AP automation')).toBeInTheDocument()
    expect(await screen.findByText('eval-001')).toBeInTheDocument()
  })

  it('settings shows the active scoring profile', async () => {
    renderApp('/settings')
    await heading('Settings')
    expect(await screen.findByDisplayValue(f.profile.name)).toBeInTheDocument()
  })

  it('unknown routes show the not-found page', async () => {
    renderApp('/nowhere')
    expect(await screen.findByText('Page not found')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to dashboard' })).toHaveAttribute('href', '/')
  })
})

describe('AI sales agent', () => {
  it('shows progress, tool calls, findings, recommendations, drafts and approvals for a run', async () => {
    renderApp('/agent/r-1')
    await heading('AI sales agent')
    expect(await screen.findByText(f.agentRun.objective, { selector: '[data-slot=card-title]' })).toBeInTheDocument()

    expect(screen.getByText('Progress')).toBeInTheDocument()
    expect(screen.getAllByText('Understand objective').length).toBeGreaterThan(0)
    expect(screen.getByText('Research findings')).toBeInTheDocument()
    expect(screen.getByText('Found one strong logistics prospect with a clear invoicing bottleneck.')).toBeInTheDocument()
    expect(screen.getByText('Lead recommendations')).toBeInTheDocument()
    expect(screen.getByText(/Finance lead at a target-size logistics firm/)).toBeInTheDocument()
    expect(await screen.findByText(f.draft.subject)).toBeInTheDocument()
    expect(await screen.findByText(f.approval.explanation)).toBeInTheDocument()
    expect(screen.getByText('Execution trace')).toBeInTheDocument()
    expect(screen.getByText(/search_leads/)).toBeInTheDocument()
  })

  it('disables starting a run until an AI provider is configured', async () => {
    renderApp('/agent')
    await heading('AI sales agent')
    expect(await screen.findByText('AI provider not configured')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /run agent/i })).toBeDisabled()
  })

  it('starts a run when configured and opens it', async () => {
    server.use(
      http.get('*/api/v1/ai/status', () => HttpResponse.json({ ...f.aiStatus, configured: true })),
      http.post('*/api/v1/agent/runs', () => HttpResponse.json({ ...f.agentRun, id: 'r-2', status: 'queued', result: null }, { status: 202 })),
      http.get('*/api/v1/agent/runs/r-2', () => HttpResponse.json({ ...f.agentRun, id: 'r-2', status: 'queued', result: null })),
      http.get('*/api/v1/agent/runs/r-2/trace', () => HttpResponse.json([])),
    )
    const { user, router } = renderApp('/agent')
    await heading('AI sales agent')
    await user.type(await screen.findByRole('textbox'), 'Find logistics leads')
    const run = screen.getByRole('button', { name: /run agent/i })
    await waitFor(() => expect(run).toBeEnabled())
    await user.click(run)
    await waitFor(() => expect(router.state.location.pathname).toBe('/agent/r-2'))
  })
})

describe('behaviour', () => {
  it('shows the API error and request id when a page fails to load', async () => {
    server.use(http.get('*/api/v1/dashboard/summary', () => apiError(500, 'internal_error', 'Database unavailable')))
    renderApp('/')
    expect(await screen.findByText('Database unavailable')).toBeInTheDocument()
    expect(screen.getByText('Request ID: req-test')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /try again/i }).length).toBeGreaterThan(0)
  })

  it('ignores unknown filter values in the URL instead of sending them to the API', async () => {
    const seen: URL[] = []
    server.use(
      http.get('*/api/v1/approvals', ({ request }) => {
        seen.push(new URL(request.url))
        return HttpResponse.json(f.page([f.approval]))
      }),
    )
    renderApp('/approvals?status=bogus&action=nope')
    expect(await screen.findByText(f.approval.explanation)).toBeInTheDocument()
    expect(seen[0]!.searchParams.get('status')).toBe('pending_approval')
    expect(seen[0]!.searchParams.has('action_type')).toBe(false)
  })

  it('approving a request posts the decision with the note', async () => {
    let body: unknown
    server.use(
      http.post('*/api/v1/approvals/a-1/approve', async ({ request }) => {
        body = await request.json()
        return HttpResponse.json({ ...f.approval, status: 'executed', can_decide: false })
      }),
    )
    const { user } = renderApp('/approvals?request=a-1')
    const approve = await screen.findByRole('button', { name: /^approve/i })
    await user.click(approve)
    await waitFor(() => expect(body).toEqual({ note: null }))
  })

  it('a bulk proposal names each lead, and falls back to a link for deleted ones', async () => {
    const bulk = {
      ...f.approval,
      action_type: 'bulk_qualify' as const,
      lead: null,
      payload: {
        from_stage: 'new',
        to_stage: 'qualified',
        items: [
          { lead_id: f.leadDetail.id, score: 91, reason: 'Latest score 91 (high)' },
          { lead_id: 'l-gone', score: 88, reason: 'Latest score 88 (high)' },
        ],
      },
      item_leads: [{ ...f.approval.lead!, stage: 'new' as const }],
    }
    server.use(http.get('*/api/v1/approvals/a-1', () => HttpResponse.json(bulk)))
    renderApp('/approvals?request=a-1')
    const sheet = await screen.findByRole('dialog', { name: 'Approval request' })
    const named = await within(sheet).findByRole('link', { name: /Hanna Vogel/ })
    expect(named).toHaveAttribute('href', `/leads/${f.leadDetail.id}`)
    expect(within(sheet).getByText('Latest score 91 (high)')).toBeInTheDocument()
    expect(within(sheet).getByRole('link', { name: 'View lead' })).toHaveAttribute('href', '/leads/l-gone')
  })

  it('only admins see user management', async () => {
    renderApp('/settings?tab=users', { user: f.manager })
    await heading('Settings')
    expect(screen.queryByRole('tab', { name: 'Users' })).not.toBeInTheDocument()
    // A manager asking for the users tab falls back to scoring.
    expect(await screen.findByDisplayValue(f.profile.name)).toBeInTheDocument()
  })

  it('admins can open user management', async () => {
    renderApp('/settings?tab=users', { user: f.admin })
    await heading('Settings')
    expect(screen.getByRole('tab', { name: 'Users' })).toHaveAttribute('aria-selected', 'true')
    const table = await screen.findByRole('table')
    expect(within(table).getByText(f.rep.email)).toBeInTheDocument()
  })

  it('sales reps do not get manager-only actions', async () => {
    renderApp('/approvals', { user: f.rep })
    await heading('Approval center')
    expect(screen.queryByRole('button', { name: /propose bulk qualification/i })).not.toBeInTheDocument()
  })
})
