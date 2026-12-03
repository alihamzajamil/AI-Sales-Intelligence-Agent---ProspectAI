import { Link } from 'react-router'

import { useDraft } from '@/api/outreach'
import { useUsers } from '@/api/users'
import { StageBadge } from '@/components/common/badges'
import { JsonBlock } from '@/components/common/JsonBlock'
import type { Approval, ApprovalDetail, LeadStage, TaskPriority } from '@/lib/api/types'
import { formatDate } from '@/lib/format'
import { TASK_PRIORITIES, labelFor } from '@/lib/labels'

// Payload shapes mirror the backend's per-action payload schemas (app/schemas/approvals.py).
interface StagePayload {
  to_stage: LeadStage
  expected_stage: LeadStage
}
interface FollowUpPayload {
  title: string
  due_date: string
  priority: TaskPriority
  notes?: string | null
  assignee_id?: string | null
}
interface AssignPayload {
  owner_id: string | null
  expected_owner_id: string | null
}
interface DraftPayload {
  draft_id: string
}
interface BulkQualifyPayload {
  items: { lead_id: string; score: number; reason: string }[]
  from_stage: LeadStage
  to_stage: LeadStage
}

function useUserName() {
  const { data: users = [] } = useUsers(true)
  return (id: string | null | undefined) => (id ? (users.find((user) => user.id === id)?.full_name ?? 'Unknown user') : 'Unassigned')
}

function DraftPreview({ draftId }: { draftId: string }) {
  const { data: draft, isPending } = useDraft(draftId)
  if (isPending) return <p className="text-sm text-muted-foreground">Loading draft…</p>
  if (!draft) return <p className="text-sm text-muted-foreground">The draft is no longer available.</p>
  return (
    <div className="flex flex-col gap-2 rounded-md border p-3 text-sm">
      <p className="font-medium">{draft.subject}</p>
      <p className="line-clamp-6 whitespace-pre-line text-muted-foreground">{draft.body}</p>
      <Link to={`/outreach?draft=${draft.id}`} className="text-xs text-primary hover:underline">
        Open in Outreach
      </Link>
    </div>
  )
}

/**
 * A readable description of what approving this request would change. Pass the detail
 * when available: it names the leads in a bulk proposal; list rows only carry their IDs.
 */
export function ProposedChange({ approval }: { approval: Approval | ApprovalDetail }) {
  const userName = useUserName()
  const payload = approval.payload

  switch (approval.action_type) {
    case 'update_lead_status': {
      const p = payload as unknown as StagePayload
      return (
        <p className="flex flex-wrap items-center gap-1.5 text-sm">
          Move from <StageBadge stage={p.expected_stage} /> to <StageBadge stage={p.to_stage} />
        </p>
      )
    }
    case 'create_follow_up': {
      const p = payload as unknown as FollowUpPayload
      return (
        <dl className="grid grid-cols-2 gap-2 text-sm">
          <div className="col-span-2">
            <dt className="text-xs text-muted-foreground">Task</dt>
            <dd>{p.title}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Due</dt>
            <dd>{formatDate(p.due_date)}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Priority</dt>
            <dd>{labelFor(TASK_PRIORITIES, p.priority)}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Assignee</dt>
            <dd>{userName(p.assignee_id)}</dd>
          </div>
          {p.notes && (
            <div className="col-span-2">
              <dt className="text-xs text-muted-foreground">Notes</dt>
              <dd>{p.notes}</dd>
            </div>
          )}
        </dl>
      )
    }
    case 'assign_lead': {
      const p = payload as unknown as AssignPayload
      return (
        <p className="text-sm">
          Reassign from <span className="font-medium">{userName(p.expected_owner_id)}</span> to{' '}
          <span className="font-medium">{userName(p.owner_id)}</span>
        </p>
      )
    }
    case 'approve_outreach_draft':
      return <DraftPreview draftId={(payload as unknown as DraftPayload).draft_id} />
    case 'bulk_qualify': {
      const p = payload as unknown as BulkQualifyPayload
      const leads = new Map(('item_leads' in approval ? approval.item_leads : []).map((lead) => [lead.id, lead]))
      return (
        <div className="flex flex-col gap-2 text-sm">
          <p className="flex flex-wrap items-center gap-1.5">
            Move {p.items.length} lead(s) from <StageBadge stage={p.from_stage} /> to <StageBadge stage={p.to_stage} />
          </p>
          <ul className="max-h-48 divide-y overflow-y-auto rounded-md border">
            {p.items.map((item) => {
              const lead = leads.get(item.lead_id)
              return (
                <li key={item.lead_id} className="flex items-center gap-3 px-3 py-1.5">
                  <div className="min-w-0 flex-1">
                    {lead ? (
                      <Link to={`/leads/${item.lead_id}`} className="block truncate font-medium hover:underline">
                        {lead.first_name} {lead.last_name}
                        <span className="font-normal text-muted-foreground"> · {lead.company_name}</span>
                      </Link>
                    ) : null}
                    <p className="truncate text-xs text-muted-foreground">{item.reason}</p>
                  </div>
                  {lead ? (
                    lead.stage !== p.from_stage && <StageBadge stage={lead.stage} />
                  ) : (
                    <Link to={`/leads/${item.lead_id}`} className="shrink-0 text-xs text-primary hover:underline">
                      View lead
                    </Link>
                  )}
                </li>
              )
            })}
          </ul>
        </div>
      )
    }
    default:
      return <JsonBlock value={payload} />
  }
}
