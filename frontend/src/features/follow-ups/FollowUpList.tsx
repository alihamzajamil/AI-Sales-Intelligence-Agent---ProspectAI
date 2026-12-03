import { Check, Pencil, Trash2 } from 'lucide-react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { useDeleteFollowUp, useUpdateFollowUp } from '@/api/followUps'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { StatusBadge } from '@/components/common/StatusBadge'
import { Button } from '@/components/ui/button'
import { errorMessage } from '@/lib/api/client'
import type { FollowUp } from '@/lib/api/types'
import { formatDate, fullName } from '@/lib/format'
import { PRIORITY_TONE, TASK_PRIORITIES, TASK_STATUSES, labelFor } from '@/lib/labels'
import { cn } from '@/lib/utils'

import { FollowUpFormDialog } from './FollowUpFormDialog'

/** Follow-up rows with complete/edit/delete actions; `showLead` adds a link to each lead. */
export function FollowUpList({ tasks, showLead = true }: { tasks: FollowUp[]; showLead?: boolean }) {
  const update = useUpdateFollowUp()
  const remove = useDeleteFollowUp()

  async function complete(task: FollowUp) {
    try {
      await update.mutateAsync({ id: task.id, status: 'done' })
      toast.success('Marked as done')
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  async function destroy(task: FollowUp) {
    try {
      await remove.mutateAsync(task.id)
      toast.success('Follow-up deleted')
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  return (
    <ul className="divide-y rounded-lg border">
      {tasks.map((task) => (
        <li key={task.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className={cn('text-sm font-medium', task.status !== 'open' && 'text-muted-foreground line-through')}>
                {task.title}
              </span>
              <StatusBadge tone={PRIORITY_TONE[task.priority]}>{labelFor(TASK_PRIORITIES, task.priority)}</StatusBadge>
              {task.origin === 'agent' && <StatusBadge tone="accent">From agent</StatusBadge>}
              {task.status !== 'open' && <StatusBadge tone="neutral">{labelFor(TASK_STATUSES, task.status)}</StatusBadge>}
            </div>
            <p className="mt-0.5 text-xs text-muted-foreground">
              <span className={cn(task.is_overdue && 'font-medium text-destructive')}>
                Due {formatDate(task.due_date)}
                {task.is_overdue && ' · overdue'}
              </span>
              {showLead && (
                <>
                  {' · '}
                  <Link to={`/leads/${task.lead.id}`} className="hover:underline">
                    {fullName(task.lead)}, {task.lead.company_name}
                  </Link>
                </>
              )}
              {' · '}
              {task.assignee?.full_name ?? 'Unassigned'}
            </p>
            {task.notes && <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">{task.notes}</p>}
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {task.status === 'open' && (
              <Button size="sm" variant="outline" disabled={update.isPending} onClick={() => void complete(task)}>
                <Check aria-hidden /> Done
              </Button>
            )}
            <FollowUpFormDialog
              task={task}
              trigger={
                <Button size="icon-sm" variant="ghost" aria-label={`Edit ${task.title}`}>
                  <Pencil />
                </Button>
              }
            />
            <ConfirmDialog
              trigger={
                <Button size="icon-sm" variant="ghost" aria-label={`Delete ${task.title}`}>
                  <Trash2 />
                </Button>
              }
              title="Delete this follow-up?"
              description="The task is removed permanently."
              confirmLabel="Delete"
              onConfirm={() => void destroy(task)}
            />
          </div>
        </li>
      ))}
    </ul>
  )
}
