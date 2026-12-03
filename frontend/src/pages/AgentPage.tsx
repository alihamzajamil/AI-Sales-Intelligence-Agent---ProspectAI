import { useQueries } from '@tanstack/react-query'
import { Bot, Check, ChevronRight, Circle, CircleDashed, Loader2, Play, Square, X } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { toast } from 'sonner'

import { isRunActive, useAgentRun, useAgentRuns, useAgentTrace, useCancelRun, useStartRun } from '@/api/agent'
import { useApprovals } from '@/api/approvals'
import { draftKeys } from '@/api/outreach'
import { AINotice } from '@/components/common/AINotice'
import { useAIConfigured } from '@/hooks/useAIConfigured'
import { ApprovalStatusBadge, DraftStatusBadge, RunStatusBadge } from '@/components/common/badges'
import { JsonBlock } from '@/components/common/JsonBlock'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { StatusBadge } from '@/components/common/StatusBadge'
import { EmptyState, ErrorState, LoadingRows } from '@/components/common/states'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Switch } from '@/components/ui/switch'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { DecisionControls } from '@/features/approvals/DecisionControls'
import { ProposedChange } from '@/features/approvals/ProposedChange'
import {
  GRAPH_STEPS,
  parseResult,
  stepStates,
  type RunResult,
  type StepState,
  type TargetProfile,
} from '@/features/agent/runResult'
import { api, errorMessage, unwrap } from '@/lib/api/client'
import type { AgentRun, TraceStep } from '@/lib/api/types'
import { formatDuration, formatNumber, formatRelative, formatUsd } from '@/lib/format'
import { APPROVAL_ACTIONS, EMAIL_TYPES, humanize, labelFor, type Tone } from '@/lib/labels'
import { cn } from '@/lib/utils'

const EXAMPLES = [
  'Find mid-market logistics companies in Germany whose finance leaders could use AP automation, and draft intro emails for the best three.',
  'Which new manufacturing leads with VP-level finance contacts should we prioritise this week? Suggest follow-ups.',
  'Research healthcare services companies with 500–5,000 employees and recommend next steps for the strongest prospects.',
]

const NEXT_ACTION_TONE: Record<string, Tone> = {
  outreach: 'success',
  follow_up: 'info',
  qualify: 'accent',
  nurture: 'neutral',
  skip: 'neutral',
}

function NewRunForm() {
  const navigate = useNavigate()
  const start = useStartRun()
  const aiConfigured = useAIConfigured()
  const [objective, setObjective] = useState('')

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    try {
      const run = await start.mutateAsync(objective.trim())
      setObjective('')
      await navigate(`/agent/${run.id}`)
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>New research task</CardTitle>
        <CardDescription>
          The agent searches the CRM, scores and ranks prospects, and proposes actions. Nothing changes until you approve it.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="flex flex-col gap-3">
          <Textarea
            aria-label="Research objective"
            rows={4}
            maxLength={2000}
            placeholder="Describe who you're looking for and what you want done…"
            value={objective}
            onChange={(event) => setObjective(event.target.value)}
          />
          <div className="flex flex-col gap-1.5">
            <p className="text-xs text-muted-foreground">Examples</p>
            {EXAMPLES.map((example) => (
              <button
                key={example}
                type="button"
                className="rounded-md border px-2.5 py-1.5 text-left text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
                onClick={() => setObjective(example)}
              >
                {example}
              </button>
            ))}
          </div>
          <Button type="submit" disabled={objective.trim().length < 10 || start.isPending || aiConfigured === false}>
            {start.isPending ? <Loader2 className="animate-spin" /> : <Play />} Run agent
          </Button>
        </form>
      </CardContent>
    </Card>
  )
}

function RunHistory({ activeId }: { activeId?: string }) {
  const [page, setPage] = useState(1)
  const [mine, setMine] = useState(true)
  const runs = useAgentRuns(page, mine)
  return (
    <Card>
      <CardHeader>
        <CardTitle>Runs</CardTitle>
        <CardAction className="flex items-center gap-2">
          <Switch id="runs-mine" checked={mine} onCheckedChange={(checked) => { setMine(checked); setPage(1) }} />
          <Label htmlFor="runs-mine" className="text-xs font-normal">
            Mine only
          </Label>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {runs.isError ? (
          <ErrorState error={runs.error} />
        ) : runs.isPending ? (
          <LoadingRows rows={4} />
        ) : runs.data.items.length === 0 ? (
          <p className="text-sm text-muted-foreground">No runs yet.</p>
        ) : (
          <>
            <ul className="-mx-2 flex flex-col">
              {runs.data.items.map((run) => (
                <li key={run.id}>
                  <Link
                    to={`/agent/${run.id}`}
                    aria-current={run.id === activeId ? 'page' : undefined}
                    className="flex flex-col gap-1 rounded-md px-2 py-2 hover:bg-muted aria-[current=page]:bg-muted"
                  >
                    <span className="line-clamp-2 text-sm">{run.objective}</span>
                    <span className="flex items-center gap-2 text-xs text-muted-foreground">
                      <RunStatusBadge status={run.status} />
                      {formatRelative(run.created_at)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
            {runs.data.total > runs.data.page_size && (
              <Pagination page={page} pageSize={runs.data.page_size} total={runs.data.total} onPageChange={setPage} />
            )}
          </>
        )}
      </CardContent>
    </Card>
  )
}

const STEP_ICON: Record<StepState, typeof Check> = { done: Check, current: Loader2, pending: Circle, skipped: CircleDashed }

function Progress({ run, trace }: { run: AgentRun; trace: TraceStep[] }) {
  const states = stepStates(run, trace)
  return (
    <ol className="flex flex-col gap-2">
      {GRAPH_STEPS.map((step) => {
        const state = states[step.node]
        const Icon = STEP_ICON[state]
        return (
          <li key={step.node} className="flex items-center gap-2.5 text-sm">
            <span
              className={cn(
                'flex size-5 items-center justify-center rounded-full border',
                state === 'done' && 'border-emerald-500 bg-emerald-500 text-white',
                state === 'current' && 'border-sky-500 text-sky-600',
                (state === 'pending' || state === 'skipped') && 'text-muted-foreground',
              )}
            >
              <Icon className={cn('size-3', state === 'current' && 'animate-spin')} aria-hidden />
            </span>
            <span className={cn(state === 'skipped' && 'text-muted-foreground', state === 'current' && 'font-medium')}>
              {step.label}
            </span>
            <span className="sr-only">({state})</span>
          </li>
        )
      })}
    </ol>
  )
}

function Metrics({ run }: { run: AgentRun }) {
  const items = [
    ['Duration', formatDuration(run.started_at, run.finished_at)],
    ['Graph steps', formatNumber(run.iterations)],
    ['Tool calls', formatNumber(run.tool_calls)],
    ['LLM calls', formatNumber(run.llm_calls)],
    ['Tokens', `${formatNumber(run.input_tokens)} / ${formatNumber(run.output_tokens)}`],
    ['Cost', formatUsd(run.cost_usd)],
  ]
  return (
    <dl className="grid grid-cols-3 gap-3 sm:grid-cols-6">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd className="text-sm font-medium tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function TargetProfileView({ profile }: { profile: TargetProfile }) {
  const filters = [
    ['Industries', profile.industries?.join(', ')],
    ['Countries', profile.countries?.join(', ')],
    [
      'Employees',
      profile.min_employees || profile.max_employees
        ? `${profile.min_employees ?? 'any'} – ${profile.max_employees ?? 'any'}`
        : undefined,
    ],
    ['Seniority', profile.seniorities?.map(humanize).join(', ')],
    ['Title keywords', profile.title_keywords?.join(', ')],
    ['Stages', profile.stages?.map(humanize).join(', ')],
    ['Semantic query', profile.semantic_query],
    ['Email type', profile.include_outreach && profile.email_type ? labelFor(EMAIL_TYPES, profile.email_type as never) : undefined],
  ].filter(([, value]) => value)
  return (
    <div className="flex flex-col gap-3">
      {profile.interpretation && <p className="text-sm">{profile.interpretation}</p>}
      <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
        {filters.map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="text-sm">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

function Findings({ result }: { result: RunResult }) {
  if (!result.summary) return <p className="text-sm text-muted-foreground">No summary was produced.</p>
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm whitespace-pre-line">{result.summary.summary}</p>
      {result.summary.key_findings && result.summary.key_findings.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs font-medium text-muted-foreground">Key findings</p>
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {result.summary.key_findings.map((finding, index) => (
              <li key={index}>{finding}</li>
            ))}
          </ul>
        </div>
      )}
      {result.summary.caveats && result.summary.caveats.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs font-medium text-muted-foreground">Caveats</p>
          <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
            {result.summary.caveats.map((caveat, index) => (
              <li key={index}>{caveat}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

function Recommendations({ result }: { result: RunResult }) {
  if (result.recommendations.length === 0) {
    return <p className="text-sm text-muted-foreground">No leads were recommended.</p>
  }
  return (
    <ol className="divide-y rounded-md border">
      {result.recommendations.map((rec, index) => (
        <li key={rec.lead_id} className="flex gap-3 px-3 py-3">
          <span className="mt-0.5 w-5 text-sm text-muted-foreground tabular-nums">{index + 1}.</span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Link to={`/leads/${rec.lead_id}`} className="text-sm font-medium hover:underline">
                {rec.name ?? 'Lead'}
              </Link>
              {rec.company && <span className="text-sm text-muted-foreground">{rec.company}</span>}
              {rec.score !== null && rec.score !== undefined && (
                <StatusBadge tone="neutral" className="tabular-nums">
                  Score {rec.score}
                </StatusBadge>
              )}
              <StatusBadge tone={NEXT_ACTION_TONE[rec.next_action] ?? 'neutral'}>{humanize(rec.next_action)}</StatusBadge>
            </div>
            <p className="mt-1 text-sm text-muted-foreground">{rec.rationale}</p>
          </div>
        </li>
      ))}
    </ol>
  )
}

function GeneratedDrafts({ draftIds }: { draftIds: string[] }) {
  const drafts = useQueries({
    queries: draftIds.map((id) => ({
      queryKey: draftKeys.detail(id),
      queryFn: () => unwrap(api.GET('/api/v1/outreach/drafts/{draft_id}', { params: { path: { draft_id: id } } })),
    })),
  })
  if (draftIds.length === 0) return <p className="text-sm text-muted-foreground">No outreach drafts were generated.</p>
  return (
    <ul className="grid gap-3 lg:grid-cols-2">
      {drafts.map((query, index) => (
        <li key={draftIds[index]} className="rounded-md border p-3">
          {query.data ? (
            <div className="flex flex-col gap-1.5">
              <div className="flex items-start gap-2">
                <p className="min-w-0 flex-1 text-sm font-medium">{query.data.subject}</p>
                <DraftStatusBadge status={query.data.status} />
              </div>
              <p className="text-xs text-muted-foreground">
                To {query.data.lead.first_name} {query.data.lead.last_name}, {query.data.lead.company_name}
              </p>
              <p className="line-clamp-4 text-sm whitespace-pre-line text-muted-foreground">{query.data.body}</p>
              <Link to={`/outreach?draft=${query.data.id}`} className="text-xs text-primary hover:underline">
                Review draft
              </Link>
            </div>
          ) : query.isError ? (
            <p className="text-sm text-muted-foreground">Draft unavailable (it may have been deleted).</p>
          ) : (
            <LoadingRows rows={2} />
          )}
        </li>
      ))}
    </ul>
  )
}

function RunApprovals({ runId, active }: { runId: string; active: boolean }) {
  const approvals = useApprovals({ agent_run_id: runId, page_size: 50 }, { refetchInterval: active ? 4_000 : undefined })
  const items = approvals.data?.items ?? []
  if (approvals.isPending) return <LoadingRows rows={2} />
  if (items.length === 0) return <p className="text-sm text-muted-foreground">The agent hasn't proposed any actions.</p>
  return (
    <ul className="flex flex-col gap-3">
      {items.map((approval) => (
        <li key={approval.id} className="flex flex-col gap-3 rounded-md border p-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium">{labelFor(APPROVAL_ACTIONS, approval.action_type)}</span>
            {approval.lead && (
              <Link to={`/leads/${approval.lead.id}`} className="text-sm text-muted-foreground hover:underline">
                {approval.lead.first_name} {approval.lead.last_name}, {approval.lead.company_name}
              </Link>
            )}
            <span className="ml-auto">
              <ApprovalStatusBadge status={approval.status} />
            </span>
          </div>
          <ProposedChange approval={approval} />
          <p className="text-sm text-muted-foreground">
            <span className="font-medium text-foreground">Why: </span>
            {approval.explanation}
          </p>
          <DecisionControls approval={approval} compact />
        </li>
      ))}
    </ul>
  )
}

const TRACE_KIND_TONE: Record<TraceStep['kind'], Tone> = {
  node: 'neutral',
  llm: 'accent',
  tool: 'info',
  guard: 'warning',
  error: 'danger',
}

function TraceRow({ step }: { step: TraceStep }) {
  const [open, setOpen] = useState(false)
  const hasDetail = step.input || step.output || step.error
  return (
    <li className="text-sm">
      <button
        type="button"
        className="flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-muted/50 disabled:cursor-default"
        onClick={() => setOpen((value) => !value)}
        disabled={!hasDetail}
        aria-expanded={hasDetail ? open : undefined}
      >
        <ChevronRight className={cn('size-3.5 shrink-0 text-muted-foreground transition-transform', open && 'rotate-90', !hasDetail && 'opacity-0')} aria-hidden />
        <span className="w-8 shrink-0 text-xs text-muted-foreground tabular-nums">#{step.seq}</span>
        <StatusBadge tone={TRACE_KIND_TONE[step.kind]}>{step.kind}</StatusBadge>
        <span className="min-w-0 flex-1 truncate">
          {step.tool_name ? <span className="font-mono text-xs">{step.tool_name}</span> : humanize(step.node)}
          {step.attempt > 1 && <span className="ml-1 text-xs text-muted-foreground">(attempt {step.attempt})</span>}
        </span>
        {step.status !== 'ok' && (
          <StatusBadge tone={step.status === 'refused' ? 'warning' : 'danger'}>{step.status}</StatusBadge>
        )}
        <span className="hidden w-16 shrink-0 text-right text-xs text-muted-foreground tabular-nums sm:block">
          {step.latency_ms !== null ? `${step.latency_ms} ms` : ''}
        </span>
      </button>
      {open && (
        <div className="flex flex-col gap-2 px-3 pb-3 pl-9">
          {step.error && <p className="text-xs text-destructive">{step.error}</p>}
          {step.input && (
            <div>
              <p className="mb-1 text-xs text-muted-foreground">Input</p>
              <JsonBlock value={step.input} />
            </div>
          )}
          {step.output && (
            <div>
              <p className="mb-1 text-xs text-muted-foreground">Output</p>
              <JsonBlock value={step.output} />
            </div>
          )}
        </div>
      )}
    </li>
  )
}

function RunDetail({ runId }: { runId: string }) {
  const run = useAgentRun(runId)
  const active = isRunActive(run.data)
  const trace = useAgentTrace(runId, active)
  const cancel = useCancelRun()

  if (run.isError) return <ErrorState error={run.error} onRetry={() => void run.refetch()} />
  if (!run.data) return <LoadingRows rows={8} />

  const data = run.data
  const result = parseResult(data)
  const steps = trace.data ?? []
  const toolCalls = steps.filter((step) => step.kind === 'tool')

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardDescription>Current task</CardDescription>
          <CardTitle className="text-base leading-snug font-medium">{data.objective}</CardTitle>
          <CardAction className="flex items-center gap-2">
            <RunStatusBadge status={data.status} />
            {active && (
              <Button
                size="sm"
                variant="outline"
                disabled={cancel.isPending || Boolean(data.cancel_requested_at)}
                onClick={() =>
                  cancel.mutate(data.id, {
                    onSuccess: () => toast.success('Cancellation requested'),
                    onError: (error) => toast.error(errorMessage(error)),
                  })
                }
              >
                <Square /> {data.cancel_requested_at ? 'Cancelling…' : 'Cancel'}
              </Button>
            )}
          </CardAction>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <Metrics run={data} />
          {data.error && (
            <Alert variant="destructive">
              <X />
              <AlertTitle>The run ended early</AlertTitle>
              <AlertDescription>{data.error}</AlertDescription>
            </Alert>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <Card>
          <CardHeader>
            <CardTitle>Progress</CardTitle>
          </CardHeader>
          <CardContent>
            <Progress run={data} trace={steps} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Target profile</CardTitle>
            <CardDescription>How the agent interpreted the objective</CardDescription>
          </CardHeader>
          <CardContent>
            {data.target_profile ? (
              <TargetProfileView profile={data.target_profile as TargetProfile} />
            ) : (
              <p className="text-sm text-muted-foreground">{active ? 'Interpreting the objective…' : 'Not available.'}</p>
            )}
          </CardContent>
        </Card>
      </div>

      {result && (
        <>
          <Card>
            <CardHeader>
              <CardTitle>Research findings</CardTitle>
            </CardHeader>
            <CardContent>
              <Findings result={result} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Lead recommendations</CardTitle>
              <CardDescription>Ranked by the agent, with the reason for each next step</CardDescription>
            </CardHeader>
            <CardContent>
              <Recommendations result={result} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Generated drafts</CardTitle>
              <CardDescription>Drafts wait in the approval queue; nothing is ever sent</CardDescription>
            </CardHeader>
            <CardContent>
              <GeneratedDrafts draftIds={result.draft_ids} />
            </CardContent>
          </Card>
        </>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Approval actions</CardTitle>
          <CardDescription>Changes the agent proposed. They only happen if you approve them.</CardDescription>
        </CardHeader>
        <CardContent>
          <RunApprovals runId={data.id} active={active} />
        </CardContent>
      </Card>

      {result && (result.errors.length > 0 || result.notes.length > 0) && (
        <Card>
          <CardHeader>
            <CardTitle>Notes and recovered errors</CardTitle>
            <CardDescription>Problems the agent worked around without restarting</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-2 text-sm">
            {result.notes.map((note, index) => (
              <p key={`note-${index}`} className="text-muted-foreground">
                {note}
              </p>
            ))}
            {result.errors.map((error, index) => (
              <p key={`error-${index}`}>
                <StatusBadge tone="danger">{humanize(error.node)}</StatusBadge>{' '}
                <span className="text-muted-foreground">
                  {error.error}: {error.message}
                </span>
              </p>
            ))}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Execution trace</CardTitle>
          <CardDescription>
            {formatNumber(steps.length)} steps · {formatNumber(toolCalls.length)} tool calls (
            {formatNumber(toolCalls.filter((step) => step.status === 'ok').length)} succeeded)
          </CardDescription>
        </CardHeader>
        <CardContent>
          {trace.isError ? (
            <ErrorState error={trace.error} />
          ) : steps.length === 0 ? (
            <p className="text-sm text-muted-foreground">{active ? 'Waiting for the worker to start…' : 'No trace recorded.'}</p>
          ) : (
            <ul className="divide-y rounded-md border">
              {steps.map((step) => (
                <TraceRow key={step.seq} step={step} />
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

export default function AgentPage() {
  const { runId } = useParams()
  return (
    <>
      <PageHeader
        title="AI sales agent"
        description="Multi-step research over your CRM, with every tool call traced and every change held for approval."
      />
      <PageBody>
        <AINotice feature="The sales agent" />
        <div className="grid gap-6 xl:grid-cols-[22rem_minmax(0,1fr)]">
          <div className="flex flex-col gap-6">
            <NewRunForm />
            <RunHistory activeId={runId} />
          </div>
          <div className="min-w-0">
            {runId ? (
              <RunDetail runId={runId} />
            ) : (
              <EmptyState
                title="Select or start a run"
                description="Pick a run from the list to see its progress, tool calls, findings and proposed actions."
                action={<Bot className="size-5 text-muted-foreground" aria-hidden />}
              />
            )}
          </div>
        </div>
      </PageBody>
    </>
  )
}
