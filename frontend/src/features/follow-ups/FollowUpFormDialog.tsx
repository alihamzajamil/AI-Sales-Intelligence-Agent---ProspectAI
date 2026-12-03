import { Loader2 } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { toast } from 'sonner'

import { useCreateFollowUp, useUpdateFollowUp } from '@/api/followUps'
import { useAuth } from '@/auth/context'
import { Field } from '@/components/common/Field'
import { OptionSelect } from '@/components/common/OptionSelect'
import { LeadPicker } from '@/components/common/pickers'
import type { PickerOption } from '@/components/common/SearchPicker'
import { UserSelect } from '@/components/common/UserSelect'
import { Alert, AlertDescription } from '@/components/ui/alert'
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
import { Textarea } from '@/components/ui/textarea'
import { errorMessage } from '@/lib/api/client'
import type { FollowUp, TaskPriority } from '@/lib/api/types'
import { fullName, todayIso } from '@/lib/format'
import { TASK_PRIORITIES } from '@/lib/labels'

interface FormState {
  title: string
  lead: PickerOption | null
  due_date: string
  priority: TaskPriority
  assignee_id: string | null
  notes: string
}

function initialState(task: FollowUp | undefined, lead: PickerOption | undefined, userId: string | null): FormState {
  return {
    title: task?.title ?? '',
    lead: task ? { id: task.lead.id, label: fullName(task.lead) } : (lead ?? null),
    due_date: task?.due_date ?? todayIso(2),
    priority: task?.priority ?? 'medium',
    assignee_id: task ? (task.assignee?.id ?? null) : userId,
    notes: task?.notes ?? '',
  }
}

/** Create a follow-up (optionally for a fixed lead) or edit an existing one. */
export function FollowUpFormDialog({
  task,
  lead,
  trigger,
}: {
  task?: FollowUp
  lead?: PickerOption
  trigger: ReactNode
}) {
  const { user } = useAuth()
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState<FormState>(() => initialState(task, lead, user?.id ?? null))
  const create = useCreateFollowUp()
  const update = useUpdateFollowUp()
  const mutation = task ? update : create

  function onOpenChange(next: boolean) {
    if (next) {
      setForm(initialState(task, lead, user?.id ?? null))
      mutation.reset()
    }
    setOpen(next)
  }

  function set<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((current) => ({ ...current, [key]: value }))
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!form.lead) return
    const body = {
      title: form.title.trim(),
      due_date: form.due_date,
      priority: form.priority,
      assignee_id: form.assignee_id,
      notes: form.notes.trim() || null,
    }
    try {
      if (task) await update.mutateAsync({ id: task.id, ...body })
      else await create.mutateAsync({ ...body, lead_id: form.lead.id })
      toast.success(task ? 'Follow-up updated' : 'Follow-up created')
      setOpen(false)
    } catch {
      // Rendered inline from mutation.error.
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{task ? 'Edit follow-up' : 'New follow-up'}</DialogTitle>
          <DialogDescription>Tasks keep the next step with a lead visible to the team.</DialogDescription>
        </DialogHeader>
        <form id="follow-up-form" onSubmit={handleSubmit} className="grid gap-4 sm:grid-cols-2">
          {mutation.isError && (
            <Alert variant="destructive" className="sm:col-span-2">
              <AlertDescription>{errorMessage(mutation.error)}</AlertDescription>
            </Alert>
          )}
          <Field label="Title" htmlFor="task-title" className="sm:col-span-2">
            <Input id="task-title" required value={form.title} onChange={(e) => set('title', e.target.value)} />
          </Field>
          <Field label="Lead" htmlFor="task-lead" className="sm:col-span-2">
            <LeadPicker
              id="task-lead"
              value={form.lead}
              onChange={(value) => set('lead', value)}
              disabled={Boolean(task || lead)}
            />
          </Field>
          <Field label="Due date" htmlFor="task-due">
            <Input id="task-due" type="date" required value={form.due_date} onChange={(e) => set('due_date', e.target.value)} />
          </Field>
          <Field label="Priority" htmlFor="task-priority">
            <OptionSelect
              id="task-priority"
              value={form.priority}
              onChange={(value) => set('priority', value ?? 'medium')}
              options={TASK_PRIORITIES}
            />
          </Field>
          <Field label="Assignee" htmlFor="task-assignee" className="sm:col-span-2">
            <UserSelect id="task-assignee" value={form.assignee_id} onChange={(value) => set('assignee_id', value)} allowUnassigned />
          </Field>
          <Field label="Notes" htmlFor="task-notes" className="sm:col-span-2">
            <Textarea id="task-notes" rows={3} value={form.notes} onChange={(e) => set('notes', e.target.value)} />
          </Field>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="follow-up-form"
            disabled={!form.title.trim() || !form.lead || !form.due_date || mutation.isPending}
          >
            {mutation.isPending && <Loader2 className="animate-spin" aria-hidden />}
            {task ? 'Save changes' : 'Create follow-up'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
