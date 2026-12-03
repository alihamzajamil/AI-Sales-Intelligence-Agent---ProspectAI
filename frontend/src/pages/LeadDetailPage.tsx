import { ArrowLeft, Mail, Pencil, Plus, Trash2 } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router'
import { toast } from 'sonner'

import { useApprovals } from '@/api/approvals'
import { useFollowUps } from '@/api/followUps'
import { useChangeStage, useDeleteLead, useLead } from '@/api/leads'
import { useDrafts } from '@/api/outreach'
import { useAuth } from '@/auth/context'
import { ApprovalStatusBadge, DraftStatusBadge, ScoreBadge, StageBadge } from '@/components/common/badges'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { DetailItem } from '@/components/common/Field'
import { OptionSelect } from '@/components/common/OptionSelect'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { ErrorState, LoadingRows } from '@/components/common/states'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { FollowUpFormDialog } from '@/features/follow-ups/FollowUpFormDialog'
import { FollowUpList } from '@/features/follow-ups/FollowUpList'
import { LeadFormDialog } from '@/features/leads/LeadFormDialog'
import { ScorePanel } from '@/features/leads/ScorePanel'
import { errorMessage } from '@/lib/api/client'
import type { LeadDetail, LeadStage } from '@/lib/api/types'
import { formatDate, formatDateTime, formatNumber, formatRelative, fullName } from '@/lib/format'
import { APPROVAL_ACTIONS, EMAIL_TYPES, LEAD_SOURCES, LEAD_STAGES, SENIORITIES, humanize, labelFor } from '@/lib/labels'

function StageControl({ lead }: { lead: LeadDetail }) {
  const changeStage = useChangeStage()
  async function onChange(stage: LeadStage | undefined) {
    if (!stage || stage === lead.stage) return
    try {
      await changeStage.mutateAsync({ id: lead.id, stage })
      toast.success(`Moved to ${labelFor(LEAD_STAGES, stage)}`)
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }
  return (
    <OptionSelect
      aria-label="Lead stage"
      className="w-48"
      value={lead.stage}
      onChange={(stage) => void onChange(stage)}
      options={LEAD_STAGES}
      disabled={changeStage.isPending}
    />
  )
}

function ContactCard({ lead }: { lead: LeadDetail }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Contact</CardTitle>
      </CardHeader>
      <CardContent>
        <dl className="grid grid-cols-2 gap-4">
          <DetailItem label="Email">
            <a href={`mailto:${lead.email}`} className="hover:underline">
              {lead.email}
            </a>
          </DetailItem>
          <DetailItem label="LinkedIn">
            {lead.linkedin_url ? (
              <a href={lead.linkedin_url} target="_blank" rel="noreferrer noopener" className="hover:underline">
                Profile
              </a>
            ) : (
              'Not in dataset'
            )}
          </DetailItem>
          <DetailItem label="Seniority">{labelFor(SENIORITIES, lead.seniority)}</DetailItem>
          <DetailItem label="Department">{lead.department ?? '—'}</DetailItem>
          <DetailItem label="Source">{labelFor(LEAD_SOURCES, lead.source)}</DetailItem>
          <DetailItem label="Owner">{lead.owner?.full_name ?? 'Unassigned'}</DetailItem>
          <DetailItem label="Created">{formatDate(lead.created_at)}</DetailItem>
          <DetailItem label="Last contacted">{formatDate(lead.last_contacted_at)}</DetailItem>
        </dl>
        {lead.notes && (
          <div className="mt-4">
            <p className="text-xs text-muted-foreground">Notes</p>
            <p className="mt-0.5 text-sm whitespace-pre-line">{lead.notes}</p>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function CompanyCard({ lead }: { lead: LeadDetail }) {
  const company = lead.company
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <Link to={`/companies/${company.id}`} className="hover:underline">
            {company.name}
          </Link>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <dl className="grid grid-cols-2 gap-4">
          <DetailItem label="Industry">{company.industry ?? '—'}</DetailItem>
          <DetailItem label="Country">{company.country ?? '—'}</DetailItem>
          <DetailItem label="Employees">
            {company.employee_count ? formatNumber(company.employee_count) : (company.employee_range ?? '—')}
          </DetailItem>
          <DetailItem label="Revenue">{company.revenue_range ?? '—'}</DetailItem>
          <DetailItem label="Website">
            {company.website ? (
              <a href={company.website} target="_blank" rel="noreferrer noopener" className="hover:underline">
                {company.domain}
              </a>
            ) : (
              company.domain
            )}
          </DetailItem>
          <DetailItem label="Founded">{company.founded_year ?? '—'}</DetailItem>
        </dl>
        {company.description && <p className="line-clamp-5 text-sm text-muted-foreground">{company.description}</p>}
      </CardContent>
    </Card>
  )
}

function StageHistory({ lead }: { lead: LeadDetail }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Stage history</CardTitle>
      </CardHeader>
      <CardContent>
        <ol className="flex flex-col gap-3 border-l pl-4">
          {[...lead.stage_history].reverse().map((event, index) => (
            <li key={index} className="relative text-sm">
              <span className="absolute top-1.5 -left-[1.3rem] size-2 rounded-full bg-border ring-4 ring-card" aria-hidden />
              <div className="flex flex-wrap items-center gap-1.5">
                {event.from_stage && (
                  <>
                    <StageBadge stage={event.from_stage} /> →
                  </>
                )}
                <StageBadge stage={event.to_stage} />
              </div>
              <p className="mt-1 text-xs text-muted-foreground">
                {humanize(event.source)} · {formatDateTime(event.created_at)}
              </p>
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  )
}

function LeadDrafts({ lead }: { lead: LeadDetail }) {
  const drafts = useDrafts({ lead_id: lead.id, page_size: 10 })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Outreach drafts</CardTitle>
        <CardAction>
          <Button size="sm" variant="outline" asChild>
            <Link to={`/outreach?lead=${lead.id}`}>
              <Mail /> Write email
            </Link>
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        {drafts.isPending ? (
          <LoadingRows rows={2} />
        ) : drafts.data?.items.length ? (
          <ul className="divide-y">
            {drafts.data.items.map((draft) => (
              <li key={draft.id}>
                <Link to={`/outreach?draft=${draft.id}`} className="flex items-center gap-3 py-2 text-sm hover:bg-muted/40">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{draft.subject}</span>
                    <span className="text-xs text-muted-foreground">
                      {labelFor(EMAIL_TYPES, draft.email_type)} · v{draft.version} · {formatRelative(draft.created_at)}
                    </span>
                  </span>
                  <DraftStatusBadge status={draft.status} />
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No drafts for this lead yet.</p>
        )}
      </CardContent>
    </Card>
  )
}

function LeadFollowUps({ lead }: { lead: LeadDetail }) {
  const tasks = useFollowUps({ lead_id: lead.id, sort: 'due_date', page_size: 20 })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Follow-ups</CardTitle>
        <CardAction>
          <FollowUpFormDialog
            lead={{ id: lead.id, label: fullName(lead) }}
            trigger={
              <Button size="sm" variant="outline">
                <Plus /> Add
              </Button>
            }
          />
        </CardAction>
      </CardHeader>
      <CardContent>
        {tasks.isPending ? (
          <LoadingRows rows={2} />
        ) : tasks.data?.items.length ? (
          <FollowUpList tasks={tasks.data.items} showLead={false} />
        ) : (
          <p className="text-sm text-muted-foreground">No follow-ups for this lead.</p>
        )}
      </CardContent>
    </Card>
  )
}

function LeadApprovals({ lead }: { lead: LeadDetail }) {
  const approvals = useApprovals({ lead_id: lead.id, page_size: 10 })
  if (!approvals.data?.items.length) return null
  return (
    <Card>
      <CardHeader>
        <CardTitle>Proposed actions</CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="divide-y">
          {approvals.data.items.map((approval) => (
            <li key={approval.id}>
              <Link
                to={`/approvals?request=${approval.id}`}
                className="flex items-center gap-3 py-2 text-sm hover:bg-muted/40"
              >
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">{labelFor(APPROVAL_ACTIONS, approval.action_type)}</span>
                  <span className="line-clamp-1 text-xs text-muted-foreground">{approval.explanation}</span>
                </span>
                <ApprovalStatusBadge status={approval.status} />
              </Link>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}

export default function LeadDetailPage() {
  const { leadId = '' } = useParams()
  const navigate = useNavigate()
  const { user, isManager } = useAuth()
  const lead = useLead(leadId)
  const remove = useDeleteLead()

  if (lead.isError) {
    return (
      <PageBody>
        <ErrorState error={lead.error} onRetry={() => void lead.refetch()} />
      </PageBody>
    )
  }
  if (!lead.data) {
    return (
      <PageBody>
        <LoadingRows rows={8} />
      </PageBody>
    )
  }

  const data = lead.data
  const canEdit = isManager || data.owner?.id === user?.id

  async function destroy() {
    try {
      await remove.mutateAsync(data.id)
      toast.success('Lead deleted')
      await navigate('/leads')
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  return (
    <>
      <div className="px-4 pt-4 md:px-8">
        <Button variant="ghost" size="sm" asChild className="-ml-2">
          <Link to="/leads">
            <ArrowLeft /> Leads
          </Link>
        </Button>
      </div>
      <PageHeader
        title={fullName(data)}
        description={
          <span className="flex flex-wrap items-center gap-2">
            {data.job_title} at {data.company.name}
            <StageBadge stage={data.stage} />
            <ScoreBadge score={data.latest_score} qualification={data.latest_qualification} />
          </span>
        }
        actions={
          <>
            {canEdit && <StageControl lead={data} />}
            {canEdit && (
              <LeadFormDialog
                lead={data}
                trigger={
                  <Button variant="outline">
                    <Pencil /> Edit
                  </Button>
                }
              />
            )}
            {isManager && (
              <ConfirmDialog
                trigger={
                  <Button variant="outline" aria-label="Delete lead">
                    <Trash2 />
                  </Button>
                }
                title="Delete this lead?"
                description="The lead and its scores, drafts and follow-ups are removed permanently."
                confirmLabel="Delete lead"
                onConfirm={() => void destroy()}
              />
            )}
          </>
        }
      />
      <PageBody>
        <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <div className="flex min-w-0 flex-col gap-6">
            <ScorePanel leadId={data.id} />
            <LeadApprovals lead={data} />
            <div className="grid gap-6 lg:grid-cols-2">
              <LeadDrafts lead={data} />
              <LeadFollowUps lead={data} />
            </div>
          </div>
          <div className="flex min-w-0 flex-col gap-6">
            <ContactCard lead={data} />
            <CompanyCard lead={data} />
            <StageHistory lead={data} />
          </div>
        </div>
      </PageBody>
    </>
  )
}
