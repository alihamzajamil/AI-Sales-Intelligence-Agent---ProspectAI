import { Bot, ClipboardCheck, Gauge, Mail, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router'

import { useDashboardSummary, usePipelineSummary } from '@/api/overview'
import { AINotice } from '@/components/common/AINotice'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { StatCard } from '@/components/common/StatCard'
import { StatusBadge } from '@/components/common/StatusBadge'
import { EmptyState, ErrorState, LoadingRows } from '@/components/common/states'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'
import type { AIActivityItem, DashboardSummary, PipelineSummary } from '@/lib/api/types'
import { formatNumber, formatPercent, formatRelative } from '@/lib/format'
import { LEAD_STAGES, STAGE_TONE, humanize, labelFor, type Tone } from '@/lib/labels'
import { cn } from '@/lib/utils'

const STAGE_BAR: Record<Tone, string> = {
  neutral: 'bg-slate-400 dark:bg-slate-500',
  info: 'bg-sky-500',
  accent: 'bg-violet-500',
  success: 'bg-emerald-500',
  warning: 'bg-amber-500',
  danger: 'bg-rose-500',
}

const ACTIVITY: Record<AIActivityItem['kind'], { icon: LucideIcon; label: string }> = {
  agent_run: { icon: Bot, label: 'Agent run' },
  lead_score: { icon: Gauge, label: 'AI score' },
  outreach_draft: { icon: Mail, label: 'Outreach draft' },
  approval_request: { icon: ClipboardCheck, label: 'Agent proposal' },
}

function activityLink(item: AIActivityItem): string {
  switch (item.kind) {
    case 'agent_run':
      return `/agent/${item.id}`
    case 'lead_score':
      return item.lead ? `/leads/${item.lead.id}` : '/leads'
    case 'outreach_draft':
      return `/outreach?draft=${item.id}`
    case 'approval_request':
      return `/approvals?request=${item.id}`
  }
}

function Kpis({ summary }: { summary: DashboardSummary }) {
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
      <StatCard label="Total leads" value={formatNumber(summary.total_leads)} to="/leads" />
      <StatCard
        label="Qualified leads"
        value={formatNumber(summary.qualified_leads)}
        hint="High fit on latest score"
        to="/leads?qualification=high"
      />
      <StatCard
        label="Average lead score"
        value={summary.average_score ?? '—'}
        hint={`${formatNumber(summary.scored_leads)} of ${formatNumber(summary.total_leads)} scored`}
      />
      <StatCard label="Outreach drafts" value={formatNumber(summary.outreach_drafts)} to="/outreach" />
      <StatCard
        label="Pending approvals"
        value={formatNumber(summary.pending_approvals)}
        to="/approvals"
        hint={summary.active_agent_runs ? `${summary.active_agent_runs} agent run(s) in progress` : undefined}
      />
      <StatCard
        label="Open follow-ups"
        value={formatNumber(summary.open_follow_ups)}
        hint={summary.overdue_follow_ups ? `${summary.overdue_follow_ups} overdue` : 'None overdue'}
        to="/follow-ups"
      />
    </div>
  )
}

function PipelineOverview({ pipeline }: { pipeline: PipelineSummary }) {
  const max = Math.max(1, ...pipeline.stages.map((stage) => stage.count))
  return (
    <ul className="flex flex-col gap-2.5">
      {pipeline.stages.map(({ stage, count }) => (
        <li key={stage}>
          <Link
            to={`/leads?stage=${stage}`}
            className="grid grid-cols-[8.5rem_1fr_3rem] items-center gap-3 rounded-md text-sm hover:bg-muted/50"
          >
            <span className="truncate text-muted-foreground">{labelFor(LEAD_STAGES, stage)}</span>
            <span className="h-2 overflow-hidden rounded-full bg-muted">
              <span
                className={cn('block h-full rounded-full', STAGE_BAR[STAGE_TONE[stage]])}
                style={{ width: `${(count / max) * 100}%` }}
              />
            </span>
            <span className="text-right tabular-nums">{formatNumber(count)}</span>
          </Link>
        </li>
      ))}
    </ul>
  )
}

function Conversions({ pipeline }: { pipeline: PipelineSummary }) {
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-3 gap-3 text-sm">
        <div>
          <p className="text-xs text-muted-foreground">Open</p>
          <p className="text-lg font-semibold tabular-nums">{formatNumber(pipeline.open_leads)}</p>
        </div>
        <div>
          <p className="text-xs text-muted-foreground">Won / lost</p>
          <p className="text-lg font-semibold tabular-nums">
            {formatNumber(pipeline.won)} / {formatNumber(pipeline.lost)}
          </p>
        </div>
        <div>
          <p className="text-xs text-muted-foreground">Win rate</p>
          <p className="text-lg font-semibold tabular-nums">{formatPercent(pipeline.win_rate)}</p>
        </div>
      </div>
      <table className="w-full text-sm">
        <caption className="sr-only">Stage-to-stage conversion</caption>
        <thead>
          <tr className="text-left text-xs text-muted-foreground">
            <th className="pb-2 font-medium">Step</th>
            <th className="pb-2 text-right font-medium">Reached</th>
            <th className="pb-2 text-right font-medium">Conversion</th>
          </tr>
        </thead>
        <tbody>
          {pipeline.conversions.map((step) => (
            <tr key={`${step.from_stage}-${step.to_stage}`} className="border-t">
              <td className="py-1.5">
                {labelFor(LEAD_STAGES, step.from_stage)} → {labelFor(LEAD_STAGES, step.to_stage)}
              </td>
              <td className="py-1.5 text-right text-muted-foreground tabular-nums">
                {formatNumber(step.reached_to)} / {formatNumber(step.reached_from)}
              </td>
              <td className="py-1.5 text-right font-medium tabular-nums">{formatPercent(step.rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-xs text-muted-foreground">
        A lead counts as reaching a stage once it has ever been there, including when stages were skipped.
      </p>
    </div>
  )
}

function QualificationMix({ summary }: { summary: DashboardSummary }) {
  const { high, medium, low, unscored } = summary.qualification
  const total = Math.max(1, high + medium + low + unscored)
  const parts = [
    { label: 'High', value: high, className: 'bg-emerald-500' },
    { label: 'Medium', value: medium, className: 'bg-amber-500' },
    { label: 'Low', value: low, className: 'bg-slate-400 dark:bg-slate-500' },
    { label: 'Not scored', value: unscored, className: 'bg-muted-foreground/20' },
  ]
  return (
    <div className="flex flex-col gap-3">
      <div className="flex h-2.5 overflow-hidden rounded-full bg-muted" aria-hidden>
        {parts.map((part) => (
          <span key={part.label} className={part.className} style={{ width: `${(part.value / total) * 100}%` }} />
        ))}
      </div>
      <ul className="grid grid-cols-2 gap-x-6 gap-y-1.5 text-sm">
        {parts.map((part) => (
          <li key={part.label} className="flex items-center gap-2">
            <span className={cn('size-2 rounded-full', part.className)} aria-hidden />
            <span className="text-muted-foreground">{part.label}</span>
            <span className="ml-auto tabular-nums">{formatNumber(part.value)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function RecentActivity({ items }: { items: AIActivityItem[] }) {
  if (items.length === 0) {
    return (
      <EmptyState
        title="No AI activity yet"
        description="AI scores, outreach drafts, agent runs and agent proposals will appear here as they happen."
      />
    )
  }
  return (
    <ul className="divide-y">
      {items.map((item) => {
        const { icon: Icon, label } = ACTIVITY[item.kind]
        return (
          <li key={`${item.kind}-${item.id}`}>
            <Link to={activityLink(item)} className="flex items-start gap-3 py-2.5 hover:bg-muted/40">
              <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md bg-muted">
                <Icon className="size-3.5 text-muted-foreground" aria-hidden />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">{item.title}</span>
                <span className="block truncate text-xs text-muted-foreground">
                  {label}
                  {item.lead && ` · ${item.lead.name}, ${item.lead.company_name}`}
                </span>
              </span>
              <span className="flex shrink-0 flex-col items-end gap-1">
                <StatusBadge tone="neutral">{humanize(item.status)}</StatusBadge>
                <span className="text-xs text-muted-foreground">{formatRelative(item.created_at)}</span>
              </span>
            </Link>
          </li>
        )
      })}
    </ul>
  )
}

export default function DashboardPage() {
  const summary = useDashboardSummary()
  const pipeline = usePipelineSummary()

  return (
    <>
      <PageHeader title="Dashboard" description="Your team's pipeline and AI activity at a glance." />
      <PageBody>
        <AINotice feature="AI scoring, outreach generation and the sales agent" />
        {summary.isError ? (
          <ErrorState error={summary.error} onRetry={() => void summary.refetch()} />
        ) : summary.data ? (
          <Kpis summary={summary.data} />
        ) : (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
            {Array.from({ length: 6 }, (_, index) => (
              <Skeleton key={index} className="h-24" />
            ))}
          </div>
        )}

        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Sales pipeline</CardTitle>
              <CardDescription>Leads currently in each stage</CardDescription>
            </CardHeader>
            <CardContent>
              {pipeline.isError ? (
                <ErrorState error={pipeline.error} onRetry={() => void pipeline.refetch()} />
              ) : pipeline.data ? (
                <PipelineOverview pipeline={pipeline.data} />
              ) : (
                <LoadingRows rows={7} />
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Lead conversion</CardTitle>
              <CardDescription>How far leads progress through the funnel</CardDescription>
            </CardHeader>
            <CardContent>{pipeline.data ? <Conversions pipeline={pipeline.data} /> : <LoadingRows rows={5} />}</CardContent>
          </Card>
        </div>

        <div className="grid gap-6 lg:grid-cols-[2fr_3fr]">
          <Card>
            <CardHeader>
              <CardTitle>Lead qualification</CardTitle>
              <CardDescription>Latest score band per lead (active scoring profile)</CardDescription>
            </CardHeader>
            <CardContent>{summary.data ? <QualificationMix summary={summary.data} /> : <LoadingRows rows={2} />}</CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Recent AI activity</CardTitle>
              <CardDescription>Model-generated scores, drafts, runs and proposals</CardDescription>
            </CardHeader>
            <CardContent>
              {summary.data ? <RecentActivity items={summary.data.recent_ai_activity} /> : <LoadingRows rows={4} />}
            </CardContent>
          </Card>
        </div>
      </PageBody>
    </>
  )
}
