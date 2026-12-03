import { Bot, ListChecks, Loader2, User } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { useApproval, useApprovals, useProposeBulkQualify } from '@/api/approvals'
import { useUsers } from '@/api/users'
import { useAuth } from '@/auth/context'
import { ApprovalStatusBadge } from '@/components/common/badges'
import { Field } from '@/components/common/Field'
import { JsonBlock } from '@/components/common/JsonBlock'
import { OptionSelect } from '@/components/common/OptionSelect'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { EmptyState, ErrorState, LoadingRows } from '@/components/common/states'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { DecisionControls } from '@/features/approvals/DecisionControls'
import { ProposedChange } from '@/features/approvals/ProposedChange'
import { useUrlState } from '@/hooks/useUrlState'
import { errorMessage } from '@/lib/api/client'
import type { ApprovalDetail } from '@/lib/api/types'
import { formatDateTime, formatRelative } from '@/lib/format'
import { APPROVAL_ACTIONS, APPROVAL_STATUSES, humanize, labelFor } from '@/lib/labels'

const PAGE_SIZE = 20

function BulkQualifyDialog() {
  const propose = useProposeBulkQualify()
  const [open, setOpen] = useState(false)
  const [minScore, setMinScore] = useState('70')
  const [limit, setLimit] = useState('50')

  async function submit() {
    try {
      const request = await propose.mutateAsync({ min_score: Number(minScore), limit: Number(limit) })
      const count = (request.payload as { items?: unknown[] }).items?.length ?? 0
      toast.success(`Proposal created for ${count} lead(s). Review it below before anything changes.`)
      setOpen(false)
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline">
          <ListChecks /> Propose bulk qualification
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Propose bulk qualification</DialogTitle>
          <DialogDescription>
            Creates one approval request to move high-scoring leads from New to Qualified. Nothing changes until it's approved.
          </DialogDescription>
        </DialogHeader>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Minimum score" htmlFor="bq-score">
            <Input id="bq-score" type="number" min={0} max={100} value={minScore} onChange={(e) => setMinScore(e.target.value)} />
          </Field>
          <Field label="At most" htmlFor="bq-limit" hint="1–200 leads">
            <Input id="bq-limit" type="number" min={1} max={200} value={limit} onChange={(e) => setLimit(e.target.value)} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button disabled={propose.isPending} onClick={() => void submit()}>
            {propose.isPending && <Loader2 className="animate-spin" />} Create proposal
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function RequestedBy({ approval }: { approval: ApprovalDetail }) {
  const { data: users = [] } = useUsers(true)
  const name = (id: string | null) => users.find((user) => user.id === id)?.full_name ?? 'Unknown user'
  if (approval.agent_run_id) {
    return (
      <Link to={`/agent/${approval.agent_run_id}`} className="inline-flex items-center gap-1.5 hover:underline">
        <Bot className="size-3.5" aria-hidden /> AI agent run
      </Link>
    )
  }
  return (
    <span className="inline-flex items-center gap-1.5">
      <User className="size-3.5" aria-hidden /> {name(approval.requested_by_user_id)}
    </span>
  )
}

function ApprovalDetailView({ id }: { id: string }) {
  const approval = useApproval(id)
  const { data: users = [] } = useUsers(true)
  if (approval.isError) return <ErrorState error={approval.error} />
  if (!approval.data) return <LoadingRows rows={6} />
  const data = approval.data
  const decider = users.find((user) => user.id === data.decided_by_id)?.full_name

  return (
    <div className="flex flex-col gap-5 px-4 pb-6">
      <dl className="grid grid-cols-2 gap-3 text-sm">
        <div>
          <dt className="text-xs text-muted-foreground">Status</dt>
          <dd>
            <ApprovalStatusBadge status={data.status} />
          </dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Requested by</dt>
          <dd>
            <RequestedBy approval={data} />
          </dd>
        </div>
        {data.lead && (
          <div className="col-span-2">
            <dt className="text-xs text-muted-foreground">Lead</dt>
            <dd>
              <Link to={`/leads/${data.lead.id}`} className="hover:underline">
                {data.lead.first_name} {data.lead.last_name}, {data.lead.company_name}
              </Link>
            </dd>
          </div>
        )}
        <div>
          <dt className="text-xs text-muted-foreground">Proposed</dt>
          <dd>{formatDateTime(data.created_at)}</dd>
        </div>
        {data.decided_at && (
          <div>
            <dt className="text-xs text-muted-foreground">Decided</dt>
            <dd>
              {formatDateTime(data.decided_at)}
              {decider && ` by ${decider}`}
            </dd>
          </div>
        )}
      </dl>

      <section>
        <h3 className="mb-2 text-xs font-medium text-muted-foreground">Proposed change</h3>
        <ProposedChange approval={data} />
      </section>

      <section>
        {/* Only agent proposals carry model-written reasoning; user proposals are rule-generated. */}
        <h3 className="mb-1 text-xs font-medium text-muted-foreground">
          {data.agent_run_id ? 'AI explanation' : 'Explanation'}
        </h3>
        <p className="text-sm">{data.explanation}</p>
      </section>

      <DecisionControls approval={data} />

      {data.decision_note && (
        <section>
          <h3 className="mb-1 text-xs font-medium text-muted-foreground">Decision note</h3>
          <p className="text-sm">{data.decision_note}</p>
        </section>
      )}

      {data.execution_result && (
        <section>
          <h3 className="mb-1 text-xs font-medium text-muted-foreground">Execution result</h3>
          <JsonBlock value={data.execution_result} />
        </section>
      )}

      <section>
        <h3 className="mb-2 text-xs font-medium text-muted-foreground">Audit trail</h3>
        <ol className="flex flex-col gap-2 border-l pl-4">
          {data.history.map((entry, index) => (
            <li key={index} className="text-sm">
              <p className="font-medium">{humanize(entry.action.replace(/^approval\./, ''))}</p>
              <p className="text-xs text-muted-foreground">
                {humanize(entry.actor_type)}
                {entry.actor_id && entry.actor_type === 'user' && ` · ${users.find((u) => u.id === entry.actor_id)?.full_name ?? 'user'}`}{' '}
                · {formatDateTime(entry.created_at)}
                {entry.request_id && ` · request ${entry.request_id.slice(0, 8)}`}
              </p>
            </li>
          ))}
        </ol>
      </section>
    </div>
  )
}

const STATUS_OPTIONS = [...APPROVAL_STATUSES, { value: 'any' as const, label: 'Any status' }]

export default function ApprovalsPage() {
  const { isManager } = useAuth()
  const url = useUrlState()
  const selectedId = url.get('request')
  // Pending first: that's the work queue. "any" shows the full history.
  const statusParam = url.oneOf('status', STATUS_OPTIONS) ?? 'pending_approval'
  const status = statusParam === 'any' ? undefined : statusParam
  const actionType = url.oneOf('action', APPROVAL_ACTIONS)
  const approvals = useApprovals({ status, action_type: actionType, page: url.page, page_size: PAGE_SIZE, sort: '-created_at' })

  return (
    <>
      <PageHeader
        title="Approval center"
        description="AI-proposed actions wait here. Approving runs the action through the backend; rejecting is final."
        actions={isManager && <BulkQualifyDialog />}
      />
      <PageBody>
        <div className="flex flex-wrap gap-3">
          <OptionSelect
            aria-label="Status"
            className="w-44"
            value={statusParam}
            onChange={(value) => url.set({ status: value, request: selectedId })}
            options={STATUS_OPTIONS}
          />
          <OptionSelect
            aria-label="Action type"
            className="w-56"
            value={actionType}
            onChange={(value) => url.set({ action: value, request: selectedId })}
            options={APPROVAL_ACTIONS}
            allLabel="All action types"
          />
        </div>

        {approvals.isError ? (
          <ErrorState error={approvals.error} onRetry={() => void approvals.refetch()} />
        ) : approvals.isPending ? (
          <LoadingRows rows={6} />
        ) : approvals.data.items.length === 0 ? (
          <EmptyState
            title={status === 'pending_approval' ? 'Nothing waiting for approval' : 'No requests match'}
            description="Agent runs and bulk qualification proposals create requests here."
          />
        ) : (
          <>
            <div className="overflow-hidden rounded-lg border">
              <Table>
                <TableHeader>
                  <TableRow className="bg-muted/40 hover:bg-muted/40">
                    <TableHead>Action</TableHead>
                    <TableHead>Lead</TableHead>
                    <TableHead className="hidden lg:table-cell">Explanation</TableHead>
                    <TableHead>Source</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="hidden md:table-cell">Proposed</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {approvals.data.items.map((approval) => (
                    <TableRow
                      key={approval.id}
                      className="cursor-pointer"
                      data-state={approval.id === selectedId ? 'selected' : undefined}
                      onClick={() => url.set({ request: approval.id, page: url.page })}
                    >
                      <TableCell className="font-medium">
                        <button
                          type="button"
                          className="text-left hover:underline"
                          onClick={(event) => {
                            event.stopPropagation()
                            url.set({ request: approval.id, page: url.page })
                          }}
                        >
                          {labelFor(APPROVAL_ACTIONS, approval.action_type)}
                        </button>
                      </TableCell>
                      <TableCell className="max-w-48 truncate">
                        {approval.lead ? `${approval.lead.first_name} ${approval.lead.last_name}` : '—'}
                      </TableCell>
                      <TableCell className="hidden max-w-md truncate text-muted-foreground lg:table-cell">
                        {approval.explanation}
                      </TableCell>
                      <TableCell className="text-muted-foreground">{approval.agent_run_id ? 'Agent' : 'User'}</TableCell>
                      <TableCell>
                        <ApprovalStatusBadge status={approval.status} />
                      </TableCell>
                      <TableCell className="hidden text-muted-foreground md:table-cell">
                        {formatRelative(approval.created_at)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            <Pagination
              page={url.page}
              pageSize={PAGE_SIZE}
              total={approvals.data.total}
              onPageChange={(page) => url.set({ page, request: selectedId })}
            />
          </>
        )}
      </PageBody>

      <Sheet open={Boolean(selectedId)} onOpenChange={(open) => !open && url.set({ request: undefined, page: url.page })}>
        <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
          <SheetHeader>
            <SheetTitle>Approval request</SheetTitle>
            <SheetDescription>Review the proposed change and the reasoning behind it.</SheetDescription>
          </SheetHeader>
          {selectedId && <ApprovalDetailView id={selectedId} />}
        </SheetContent>
      </Sheet>
    </>
  )
}
