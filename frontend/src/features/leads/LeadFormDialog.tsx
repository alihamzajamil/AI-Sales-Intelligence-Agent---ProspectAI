import { Loader2 } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { toast } from 'sonner'

import { useCreateLead, useUpdateLead } from '@/api/leads'
import { useAuth } from '@/auth/context'
import { Field } from '@/components/common/Field'
import { OptionSelect } from '@/components/common/OptionSelect'
import { CompanyPicker } from '@/components/common/pickers'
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
import type { LeadDetail, LeadSource, LeadStage, Seniority } from '@/lib/api/types'
import { LEAD_SOURCES, LEAD_STAGES, SENIORITIES } from '@/lib/labels'

interface FormState {
  first_name: string
  last_name: string
  email: string
  job_title: string
  seniority: Seniority | undefined
  department: string
  company: PickerOption | null
  stage: LeadStage
  source: LeadSource
  owner_id: string | null
  linkedin_url: string
  notes: string
}

function initialState(lead: LeadDetail | undefined, currentUserId: string): FormState {
  return {
    first_name: lead?.first_name ?? '',
    last_name: lead?.last_name ?? '',
    email: lead?.email ?? '',
    job_title: lead?.job_title ?? '',
    // "unknown" means it was inferred and not recognised; leave it for the server to infer again.
    seniority: lead && lead.seniority !== 'unknown' ? lead.seniority : undefined,
    department: lead?.department ?? '',
    company: lead ? { id: lead.company.id, label: lead.company.name } : null,
    stage: lead?.stage ?? 'new',
    source: lead?.source ?? 'manual',
    owner_id: lead ? (lead.owner?.id ?? null) : currentUserId,
    linkedin_url: lead?.linkedin_url ?? '',
    notes: lead?.notes ?? '',
  }
}

const orNull = (value: string) => (value.trim() === '' ? null : value.trim())

/** Create a lead, or edit one when `lead` is given. Stage changes go through the pipeline. */
export function LeadFormDialog({ lead, trigger }: { lead?: LeadDetail; trigger: ReactNode }) {
  const { user, isManager } = useAuth()
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState<FormState>(() => initialState(lead, user?.id ?? ''))
  const create = useCreateLead()
  const update = useUpdateLead(lead?.id ?? '')
  const mutation = lead ? update : create

  function onOpenChange(next: boolean) {
    if (next) {
      setForm(initialState(lead, user?.id ?? ''))
      mutation.reset()
    }
    setOpen(next)
  }

  function set<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((current) => ({ ...current, [key]: value }))
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!form.company) return
    const common = {
      first_name: form.first_name.trim(),
      last_name: form.last_name.trim(),
      email: form.email.trim(),
      job_title: form.job_title.trim(),
      seniority: form.seniority ?? null,
      department: orNull(form.department),
      company_id: form.company.id,
      source: form.source,
      linkedin_url: orNull(form.linkedin_url),
      notes: orNull(form.notes),
    }
    try {
      if (lead) {
        // Only managers can reassign; sending an unchanged owner would still be rejected.
        await update.mutateAsync(isManager ? { ...common, owner_id: form.owner_id } : common)
        toast.success('Lead updated')
      } else {
        await create.mutateAsync({ ...common, stage: form.stage, owner_id: form.owner_id })
        toast.success('Lead created')
      }
      setOpen(false)
    } catch {
      // The error is rendered inside the dialog from mutation.error.
    }
  }

  const canSubmit =
    form.first_name.trim() && form.last_name.trim() && form.email.trim() && form.job_title.trim() && form.company

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{lead ? 'Edit lead' : 'New lead'}</DialogTitle>
          <DialogDescription>
            {lead ? 'Update contact and ownership details.' : 'Add a contact to the CRM. Seniority is inferred from the title if left blank.'}
          </DialogDescription>
        </DialogHeader>
        <form id="lead-form" onSubmit={handleSubmit} className="grid gap-4 sm:grid-cols-2">
          {mutation.isError && (
            <Alert variant="destructive" className="sm:col-span-2">
              <AlertDescription>{errorMessage(mutation.error)}</AlertDescription>
            </Alert>
          )}
          <Field label="First name" htmlFor="lead-first">
            <Input id="lead-first" required value={form.first_name} onChange={(e) => set('first_name', e.target.value)} />
          </Field>
          <Field label="Last name" htmlFor="lead-last">
            <Input id="lead-last" required value={form.last_name} onChange={(e) => set('last_name', e.target.value)} />
          </Field>
          <Field label="Email" htmlFor="lead-email">
            <Input id="lead-email" type="email" required value={form.email} onChange={(e) => set('email', e.target.value)} />
          </Field>
          <Field label="Job title" htmlFor="lead-title">
            <Input id="lead-title" required value={form.job_title} onChange={(e) => set('job_title', e.target.value)} />
          </Field>
          <Field label="Company" htmlFor="lead-company">
            <CompanyPicker id="lead-company" value={form.company} onChange={(company) => set('company', company)} />
          </Field>
          <Field label="Seniority" htmlFor="lead-seniority">
            <OptionSelect
              id="lead-seniority"
              value={form.seniority}
              onChange={(value) => set('seniority', value)}
              options={SENIORITIES.filter((option) => option.value !== 'unknown')}
              allLabel="Infer from title"
            />
          </Field>
          <Field label="Department" htmlFor="lead-department">
            <Input id="lead-department" value={form.department} onChange={(e) => set('department', e.target.value)} />
          </Field>
          <Field label="Source" htmlFor="lead-source">
            <OptionSelect
              id="lead-source"
              value={form.source}
              onChange={(value) => set('source', value ?? 'manual')}
              options={LEAD_SOURCES}
            />
          </Field>
          {!lead && (
            <Field label="Stage" htmlFor="lead-stage">
              <OptionSelect
                id="lead-stage"
                value={form.stage}
                onChange={(value) => set('stage', value ?? 'new')}
                options={LEAD_STAGES}
              />
            </Field>
          )}
          <Field
            label="Owner"
            htmlFor="lead-owner"
            hint={isManager ? undefined : 'Only managers can assign leads to other people.'}
          >
            <UserSelect
              id="lead-owner"
              value={form.owner_id}
              onChange={(value) => set('owner_id', value)}
              allowUnassigned
              disabled={!isManager}
            />
          </Field>
          <Field label="LinkedIn URL" htmlFor="lead-linkedin" className="sm:col-span-2">
            <Input
              id="lead-linkedin"
              placeholder="https://www.linkedin.com/in/…"
              value={form.linkedin_url}
              onChange={(e) => set('linkedin_url', e.target.value)}
            />
          </Field>
          <Field label="Notes" htmlFor="lead-notes" className="sm:col-span-2">
            <Textarea id="lead-notes" rows={3} value={form.notes} onChange={(e) => set('notes', e.target.value)} />
          </Field>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button type="submit" form="lead-form" disabled={!canSubmit || mutation.isPending}>
            {mutation.isPending && <Loader2 className="animate-spin" aria-hidden />}
            {lead ? 'Save changes' : 'Create lead'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
