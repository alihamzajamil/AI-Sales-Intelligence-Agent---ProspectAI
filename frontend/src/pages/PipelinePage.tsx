import { MoreHorizontal } from 'lucide-react'
import { useState, type DragEvent } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { useChangeStage, useLeads } from '@/api/leads'
import { usePipelineSummary } from '@/api/overview'
import { useAuth } from '@/auth/context'
import { ScoreBadge } from '@/components/common/badges'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { ErrorState } from '@/components/common/states'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { errorMessage } from '@/lib/api/client'
import type { LeadListItem, LeadStage } from '@/lib/api/types'
import { formatNumber, formatPercent, fullName } from '@/lib/format'
import { LEAD_STAGES, STAGE_TONE, labelFor, type Tone } from '@/lib/labels'
import { cn } from '@/lib/utils'

// Columns show the strongest leads first; the full list is one click away on the Leads page.
const COLUMN_LIMIT = 30
const DRAG_TYPE = 'application/x-prospectai-lead'

const ACCENT: Record<Tone, string> = {
  neutral: 'bg-slate-400',
  info: 'bg-sky-500',
  accent: 'bg-violet-500',
  success: 'bg-emerald-500',
  warning: 'bg-amber-500',
  danger: 'bg-rose-500',
}

function LeadCard({
  lead,
  canMove,
  onMove,
}: {
  lead: LeadListItem
  canMove: boolean
  onMove: (lead: LeadListItem, stage: LeadStage) => void
}) {
  function onDragStart(event: DragEvent<HTMLDivElement>) {
    event.dataTransfer.setData(DRAG_TYPE, JSON.stringify({ id: lead.id, stage: lead.stage }))
    event.dataTransfer.effectAllowed = 'move'
  }
  return (
    <div
      draggable={canMove}
      onDragStart={onDragStart}
      className={cn('group rounded-lg border bg-card p-3 shadow-xs', canMove && 'cursor-grab active:cursor-grabbing')}
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <Link to={`/leads/${lead.id}`} className="block truncate text-sm font-medium hover:underline">
            {fullName(lead)}
          </Link>
          <p className="truncate text-xs text-muted-foreground">{lead.company.name}</p>
        </div>
        {canMove && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="icon-xs" variant="ghost" aria-label={`Move ${fullName(lead)}`}>
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel>Move to</DropdownMenuLabel>
              {LEAD_STAGES.filter((stage) => stage.value !== lead.stage).map((stage) => (
                <DropdownMenuItem key={stage.value} onSelect={() => onMove(lead, stage.value)}>
                  {stage.label}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      <div className="mt-2 flex items-center justify-between gap-2">
        <ScoreBadge score={lead.latest_score} qualification={lead.latest_qualification} />
        <span className="truncate text-xs text-muted-foreground">{lead.owner?.full_name ?? 'Unassigned'}</span>
      </div>
    </div>
  )
}

function Column({
  stage,
  ownerId,
  canMoveLead,
  onMove,
}: {
  stage: LeadStage
  ownerId?: string
  canMoveLead: (lead: LeadListItem) => boolean
  onMove: (lead: { id: string; stage: LeadStage }, stage: LeadStage) => void
}) {
  const leads = useLeads({ stage: [stage], owner_id: ownerId, sort: '-latest_score', page_size: COLUMN_LIMIT })
  const [over, setOver] = useState(false)
  const total = leads.data?.total ?? 0

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setOver(false)
    const raw = event.dataTransfer.getData(DRAG_TYPE)
    if (!raw) return
    const dragged = JSON.parse(raw) as { id: string; stage: LeadStage }
    if (dragged.stage !== stage) onMove(dragged, stage)
  }

  return (
    <section
      aria-label={labelFor(LEAD_STAGES, stage)}
      className={cn('flex w-72 shrink-0 flex-col rounded-xl bg-muted/50 transition-colors', over && 'bg-muted ring-2 ring-ring/40')}
      onDragOver={(event) => {
        if (event.dataTransfer.types.includes(DRAG_TYPE)) {
          event.preventDefault()
          setOver(true)
        }
      }}
      onDragLeave={() => setOver(false)}
      onDrop={onDrop}
    >
      <header className="flex items-center gap-2 px-3 py-2.5">
        <span className={cn('size-2 rounded-full', ACCENT[STAGE_TONE[stage]])} aria-hidden />
        <h2 className="text-sm font-medium">{labelFor(LEAD_STAGES, stage)}</h2>
        <span className="ml-auto text-xs text-muted-foreground tabular-nums">{formatNumber(total)}</span>
      </header>
      <div className="flex min-h-24 flex-col gap-2 px-2 pb-2">
        {leads.isError && <ErrorState error={leads.error} />}
        {leads.isPending && Array.from({ length: 3 }, (_, index) => <Skeleton key={index} className="h-20" />)}
        {leads.data?.items.map((lead) => (
          <LeadCard key={lead.id} lead={lead} canMove={canMoveLead(lead)} onMove={(item, next) => onMove(item, next)} />
        ))}
        {total > COLUMN_LIMIT && (
          <Link
            to={`/leads?stage=${stage}${ownerId ? `&owner=${ownerId}` : ''}`}
            className="px-1 py-1 text-xs text-muted-foreground hover:text-foreground"
          >
            +{formatNumber(total - COLUMN_LIMIT)} more in Leads
          </Link>
        )}
      </div>
    </section>
  )
}

export default function PipelinePage() {
  const { user, isManager } = useAuth()
  const [mine, setMine] = useState(false)
  const summary = usePipelineSummary(mine)
  const changeStage = useChangeStage()

  function move(lead: { id: string; stage: LeadStage }, stage: LeadStage) {
    changeStage.mutate(
      { id: lead.id, stage },
      {
        onSuccess: (updated) => toast.success(`${fullName(updated)} moved to ${labelFor(LEAD_STAGES, stage)}`),
        onError: (error) => toast.error(errorMessage(error)),
      },
    )
  }

  return (
    <>
      <PageHeader
        title="Sales pipeline"
        description="Drag a card, or use its menu, to move a lead to another stage."
        actions={
          <div className="flex items-center gap-2">
            <Switch id="pipeline-mine" checked={mine} onCheckedChange={setMine} />
            <Label htmlFor="pipeline-mine" className="font-normal">
              My leads only
            </Label>
          </div>
        }
      />
      <PageBody>
        {summary.data && (
          <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
            <div>
              <dt className="text-xs text-muted-foreground">Leads</dt>
              <dd className="font-semibold tabular-nums">{formatNumber(summary.data.total_leads)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Open</dt>
              <dd className="font-semibold tabular-nums">{formatNumber(summary.data.open_leads)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Win rate</dt>
              <dd className="font-semibold tabular-nums">{formatPercent(summary.data.win_rate)}</dd>
            </div>
            {summary.data.conversions.map((step) => (
              <div key={`${step.from_stage}-${step.to_stage}`} className="hidden lg:block">
                <dt className="text-xs text-muted-foreground">
                  {labelFor(LEAD_STAGES, step.from_stage)} → {labelFor(LEAD_STAGES, step.to_stage)}
                </dt>
                <dd className="font-semibold tabular-nums">{formatPercent(step.rate)}</dd>
              </div>
            ))}
          </dl>
        )}
        <div className="-mx-4 overflow-x-auto px-4 pb-2 md:-mx-8 md:px-8">
          <div className="flex gap-3">
            {LEAD_STAGES.map((stage) => (
              <Column
                key={stage.value}
                stage={stage.value}
                ownerId={mine ? user?.id : undefined}
                canMoveLead={(lead) => isManager || lead.owner?.id === user?.id}
                onMove={move}
              />
            ))}
          </div>
        </div>
      </PageBody>
    </>
  )
}
