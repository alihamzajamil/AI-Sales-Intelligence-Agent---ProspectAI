import { Plus } from 'lucide-react'

import { useFollowUps, type FollowUpListParams } from '@/api/followUps'
import { OptionSelect } from '@/components/common/OptionSelect'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { EmptyState, ErrorState, LoadingRows } from '@/components/common/states'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { FollowUpFormDialog } from '@/features/follow-ups/FollowUpFormDialog'
import { FollowUpList } from '@/features/follow-ups/FollowUpList'
import { useUrlState } from '@/hooks/useUrlState'
import { TASK_STATUSES } from '@/lib/labels'

const PAGE_SIZE = 25
type Sort = NonNullable<FollowUpListParams['sort']>

const SCOPES: { value: 'mine' | 'all'; label: string }[] = [
  { value: 'mine', label: 'My tasks' },
  { value: 'all', label: 'Whole team' },
]
const STATUS_OPTIONS = [...TASK_STATUSES, { value: 'any' as const, label: 'Any status' }]
const SORTS: { value: Sort; label: string }[] = [
  { value: 'due_date', label: 'Due soonest' },
  { value: '-due_date', label: 'Due latest' },
  { value: '-created_at', label: 'Newest' },
]

export default function FollowUpsPage() {
  const url = useUrlState()
  // Default view: my open tasks, soonest first. "all" in the URL widens it to the team.
  const scope = url.oneOf('scope', SCOPES) ?? 'mine'
  // Open tasks by default; "any" in the URL removes the status filter.
  const statusParam = url.oneOf('status', STATUS_OPTIONS) ?? 'open'
  const status = statusParam === 'any' ? undefined : statusParam
  const overdue = url.get('overdue') === 'true'
  const sort = url.oneOf('sort', SORTS) ?? 'due_date'
  const tasks = useFollowUps({
    mine: scope === 'mine',
    status: status ? [status] : undefined,
    overdue,
    sort,
    page: url.page,
    page_size: PAGE_SIZE,
  })

  return (
    <>
      <PageHeader
        title="Follow-ups"
        description="Next steps with leads, including tasks the agent proposed and you approved."
        actions={
          <FollowUpFormDialog
            trigger={
              <Button>
                <Plus /> New follow-up
              </Button>
            }
          />
        }
      />
      <PageBody>
        <div className="flex flex-wrap items-center gap-3">
          <OptionSelect
            aria-label="Whose tasks"
            className="w-44"
            value={scope}
            onChange={(value) => url.set({ scope: value ?? 'mine' })}
            options={SCOPES}
          />
          <OptionSelect
            aria-label="Status"
            className="w-40"
            value={statusParam}
            onChange={(value) => url.set({ status: value })}
            options={STATUS_OPTIONS}
          />
          <OptionSelect
            aria-label="Sort"
            className="w-44"
            value={sort}
            onChange={(value) => url.set({ sort: value })}
            options={SORTS}
          />
          <div className="flex items-center gap-2">
            <Switch id="overdue" checked={overdue} onCheckedChange={(checked) => url.set({ overdue: checked })} />
            <Label htmlFor="overdue" className="font-normal">
              Overdue only
            </Label>
          </div>
        </div>
        {tasks.isError ? (
          <ErrorState error={tasks.error} onRetry={() => void tasks.refetch()} />
        ) : tasks.isPending ? (
          <LoadingRows rows={6} />
        ) : tasks.data.items.length === 0 ? (
          <EmptyState title="Nothing here" description="No follow-ups match these filters." />
        ) : (
          <>
            <FollowUpList tasks={tasks.data.items} />
            <Pagination page={url.page} pageSize={PAGE_SIZE} total={tasks.data.total} onPageChange={(page) => url.set({ page })} />
          </>
        )}
      </PageBody>
    </>
  )
}
