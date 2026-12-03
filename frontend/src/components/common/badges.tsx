import type { AgentRunStatus, ApprovalStatus, DraftStatus, LeadStage, Qualification } from '@/lib/api/types'
import {
  APPROVAL_STATUSES,
  APPROVAL_STATUS_TONE,
  DRAFT_STATUSES,
  DRAFT_STATUS_TONE,
  LEAD_STAGES,
  QUALIFICATION_TONE,
  RUN_STATUS_TONE,
  STAGE_TONE,
  humanize,
  labelFor,
} from '@/lib/labels'
import { cn } from '@/lib/utils'

import { StatusBadge } from './StatusBadge'

export function StageBadge({ stage }: { stage: LeadStage }) {
  return <StatusBadge tone={STAGE_TONE[stage]}>{labelFor(LEAD_STAGES, stage)}</StatusBadge>
}

export function DraftStatusBadge({ status }: { status: DraftStatus }) {
  return <StatusBadge tone={DRAFT_STATUS_TONE[status]}>{labelFor(DRAFT_STATUSES, status)}</StatusBadge>
}

export function ApprovalStatusBadge({ status }: { status: ApprovalStatus }) {
  return (
    <StatusBadge tone={APPROVAL_STATUS_TONE[status]}>{labelFor(APPROVAL_STATUSES, status)}</StatusBadge>
  )
}

export function RunStatusBadge({ status }: { status: AgentRunStatus }) {
  return (
    <StatusBadge tone={RUN_STATUS_TONE[status]}>
      {status === 'running' && <span className="size-1.5 animate-pulse rounded-full bg-current" aria-hidden />}
      {humanize(status)}
    </StatusBadge>
  )
}

/** A lead's latest score with its qualification band; "Not scored" rather than a fake 0. */
export function ScoreBadge({
  score,
  qualification,
  className,
}: {
  score: number | null | undefined
  qualification: Qualification | null | undefined
  className?: string
}) {
  if (score === null || score === undefined || !qualification) {
    return <span className={cn('text-xs text-muted-foreground', className)}>Not scored</span>
  }
  return (
    <StatusBadge tone={QUALIFICATION_TONE[qualification]} className={cn('tabular-nums', className)}>
      {score}
      <span className="font-normal opacity-80">· {humanize(qualification)}</span>
    </StatusBadge>
  )
}
