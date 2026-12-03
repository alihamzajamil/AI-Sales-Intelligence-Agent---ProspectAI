import { Check, Copy, Loader2, Plus, RefreshCw, Save, Sparkles, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { useLead } from '@/api/leads'
import {
  useApproveDraft,
  useDeleteDraft,
  useDraft,
  useDrafts,
  useGenerateDraft,
  useRegenerateDraft,
  useUpdateDraft,
} from '@/api/outreach'
import { AINotice } from '@/components/common/AINotice'
import { useAIConfigured } from '@/hooks/useAIConfigured'
import { DraftStatusBadge } from '@/components/common/badges'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Field } from '@/components/common/Field'
import { OptionSelect } from '@/components/common/OptionSelect'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { LeadPicker } from '@/components/common/pickers'
import type { PickerOption } from '@/components/common/SearchPicker'
import { EmptyState, ErrorState, LoadingRows } from '@/components/common/states'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { PersonalizationReport } from '@/features/outreach/GroundingReport'
import { useUrlState } from '@/hooks/useUrlState'
import { errorMessage } from '@/lib/api/client'
import type { Draft, DraftStatus, EmailTone, EmailType } from '@/lib/api/types'
import { formatRelative, formatUsd, fullName } from '@/lib/format'
import { DRAFT_STATUSES, EMAIL_TONES, EMAIL_TYPES, labelFor } from '@/lib/labels'

const PAGE_SIZE = 15

function GenerateForm({ initialLeadId, onCreated }: { initialLeadId?: string; onCreated: (draft: Draft) => void }) {
  const generate = useGenerateDraft()
  const aiConfigured = useAIConfigured()
  const presetLead = useLead(initialLeadId ?? '')
  const [lead, setLead] = useState<PickerOption | null>(null)
  const [emailType, setEmailType] = useState<EmailType>('cold_outreach')
  const [tone, setTone] = useState<EmailTone>('professional')
  const [productNotes, setProductNotes] = useState('')

  // Fill the lead in once it loads when arriving from a lead page (?lead=…).
  const preset = initialLeadId && presetLead.data ? { id: presetLead.data.id, label: fullName(presetLead.data) } : null
  const selected = lead ?? preset

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected) return
    try {
      const draft = await generate.mutateAsync({
        lead_id: selected.id,
        email_type: emailType,
        tone,
        product_notes: productNotes.trim() || null,
      })
      toast.success('Draft generated')
      onCreated(draft)
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Write a personalised email</CardTitle>
        <CardDescription>
          Built from the lead's profile, company facts, latest score and the sales playbook. Nothing is sent.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="grid gap-4 sm:grid-cols-2">
          <Field label="Lead" htmlFor="gen-lead" className="sm:col-span-2">
            <LeadPicker id="gen-lead" value={selected} onChange={setLead} />
          </Field>
          <Field label="Email type" htmlFor="gen-type">
            <OptionSelect id="gen-type" value={emailType} onChange={(value) => setEmailType(value ?? 'cold_outreach')} options={EMAIL_TYPES} />
          </Field>
          <Field label="Tone" htmlFor="gen-tone">
            <OptionSelect id="gen-tone" value={tone} onChange={(value) => setTone(value ?? 'professional')} options={EMAIL_TONES} />
          </Field>
          <Field
            label="Product information (optional)"
            htmlFor="gen-notes"
            hint="Anything specific to mention: an offer, a case study, a feature."
            className="sm:col-span-2"
          >
            <Textarea id="gen-notes" rows={3} value={productNotes} onChange={(event) => setProductNotes(event.target.value)} />
          </Field>
          <div className="sm:col-span-2">
            <Button type="submit" disabled={!selected || generate.isPending || aiConfigured === false}>
              {generate.isPending ? <Loader2 className="animate-spin" /> : <Sparkles />}
              {generate.isPending ? 'Generating…' : 'Generate draft'}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  )
}

function DraftEditor({ draft, onSelect }: { draft: Draft; onSelect: (id: string | undefined) => void }) {
  const update = useUpdateDraft()
  const regenerate = useRegenerateDraft()
  const approve = useApproveDraft()
  const remove = useDeleteDraft()
  const aiConfigured = useAIConfigured()
  const [subject, setSubject] = useState(draft.subject)
  const [body, setBody] = useState(draft.body)
  const [tone, setTone] = useState<EmailTone>(draft.tone)
  const [emailType, setEmailType] = useState<EmailType>(draft.email_type)

  // Reset local edits when another draft (or a newer version of this one) is shown.
  const [shownKey, setShownKey] = useState(`${draft.id}:${draft.updated_at}`)
  if (shownKey !== `${draft.id}:${draft.updated_at}`) {
    setShownKey(`${draft.id}:${draft.updated_at}`)
    setSubject(draft.subject)
    setBody(draft.body)
    setTone(draft.tone)
    setEmailType(draft.email_type)
  }

  const locked = draft.status === 'pending_approval'
  const dirty = subject !== draft.subject || body !== draft.body

  async function save() {
    try {
      await update.mutateAsync({ id: draft.id, subject, body })
      toast.success(draft.status === 'approved' ? 'Saved. The edited draft needs approving again.' : 'Draft saved')
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(`Subject: ${subject}\n\n${body}`)
      toast.success('Copied to clipboard')
    } catch {
      toast.error('Copying is blocked in this browser; select the text manually.')
    }
  }

  async function regen() {
    try {
      const next = await regenerate.mutateAsync({ id: draft.id, tone, email_type: emailType })
      toast.success(`Version ${next.version} generated`)
      onSelect(next.id)
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2">
            {labelFor(EMAIL_TYPES, draft.email_type)} to{' '}
            <Link to={`/leads/${draft.lead.id}`} className="hover:underline">
              {draft.lead.first_name} {draft.lead.last_name}
            </Link>
            <DraftStatusBadge status={draft.status} />
          </CardTitle>
          <CardDescription>
            {draft.lead.job_title}, {draft.lead.company_name} · {draft.lead.email} · v{draft.version}
            {draft.is_user_edited && ' · edited'}
          </CardDescription>
          <CardAction className="flex gap-1">
            <Button size="sm" variant="outline" onClick={() => void copy()}>
              <Copy /> Copy
            </Button>
            <ConfirmDialog
              trigger={
                <Button size="icon-sm" variant="ghost" aria-label="Delete draft">
                  <Trash2 />
                </Button>
              }
              title="Delete this draft?"
              description="This version is removed permanently. Other versions are kept."
              confirmLabel="Delete draft"
              onConfirm={() =>
                remove.mutate(draft.id, {
                  onSuccess: () => {
                    toast.success('Draft deleted')
                    onSelect(undefined)
                  },
                  onError: (error) => toast.error(errorMessage(error)),
                })
              }
            />
          </CardAction>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {locked && (
            <Alert>
              <AlertDescription>
                The agent proposed this draft. It's read-only until it is approved or rejected in the{' '}
                <Link to="/approvals?status=pending_approval" className="underline">
                  Approval Center
                </Link>
                .
              </AlertDescription>
            </Alert>
          )}
          <Field label="Subject" htmlFor="draft-subject">
            <Input id="draft-subject" value={subject} readOnly={locked} onChange={(event) => setSubject(event.target.value)} />
          </Field>
          <Field label="Body" htmlFor="draft-body">
            <Textarea
              id="draft-body"
              rows={14}
              value={body}
              readOnly={locked}
              onChange={(event) => setBody(event.target.value)}
              className="font-[inherit] leading-relaxed"
            />
          </Field>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" disabled={!dirty || locked || update.isPending} onClick={() => void save()}>
              {update.isPending ? <Loader2 className="animate-spin" /> : <Save />} Save
            </Button>
            <Button
              disabled={draft.status !== 'draft' || dirty || approve.isPending}
              title={dirty ? 'Save your edits before approving' : undefined}
              onClick={() =>
                approve.mutate(draft.id, {
                  onSuccess: () => toast.success('Draft approved'),
                  onError: (error) => toast.error(errorMessage(error)),
                })
              }
            >
              <Check /> Approve
            </Button>
          </div>
          <div className="flex flex-wrap items-end gap-2 border-t pt-4">
            <Field label="Tone" htmlFor="regen-tone" className="w-40">
              <OptionSelect id="regen-tone" value={tone} onChange={(value) => setTone(value ?? draft.tone)} options={EMAIL_TONES} />
            </Field>
            <Field label="Email type" htmlFor="regen-type" className="w-48">
              <OptionSelect
                id="regen-type"
                value={emailType}
                onChange={(value) => setEmailType(value ?? draft.email_type)}
                options={EMAIL_TYPES}
              />
            </Field>
            <Button variant="outline" disabled={regenerate.isPending || aiConfigured === false} onClick={() => void regen()}>
              {regenerate.isPending ? <Loader2 className="animate-spin" /> : <RefreshCw />} Regenerate
            </Button>
          </div>
          {draft.model && (
            <p className="text-xs text-muted-foreground">
              {draft.model} · {draft.input_tokens ?? 0} in / {draft.output_tokens ?? 0} out tokens · {formatUsd(draft.cost_usd)}
            </p>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Personalisation</CardTitle>
          <CardDescription>Lead-specific facts behind this email, checked against the CRM record</CardDescription>
        </CardHeader>
        <CardContent>
          <PersonalizationReport draft={draft} />
        </CardContent>
      </Card>
    </div>
  )
}

function DraftList({ selectedId, onSelect }: { selectedId?: string; onSelect: (id: string) => void }) {
  const [status, setStatus] = useState<DraftStatus | undefined>()
  const [mine, setMine] = useState(false)
  const [page, setPage] = useState(1)
  const drafts = useDrafts({ status, mine, page, page_size: PAGE_SIZE, sort: '-created_at' })

  return (
    <Card>
      <CardHeader>
        <CardTitle>Drafts</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex items-center gap-3">
          <OptionSelect
            aria-label="Draft status"
            value={status}
            onChange={(value) => {
              setStatus(value)
              setPage(1)
            }}
            options={DRAFT_STATUSES}
            allLabel="All statuses"
          />
          <div className="flex shrink-0 items-center gap-2">
            <Switch id="drafts-mine" checked={mine} onCheckedChange={(checked) => { setMine(checked); setPage(1) }} />
            <Label htmlFor="drafts-mine" className="text-xs font-normal">
              Mine
            </Label>
          </div>
        </div>
        {drafts.isError ? (
          <ErrorState error={drafts.error} />
        ) : drafts.isPending ? (
          <LoadingRows rows={5} />
        ) : drafts.data.items.length === 0 ? (
          <p className="py-4 text-center text-sm text-muted-foreground">No drafts.</p>
        ) : (
          <>
            <ul className="-mx-2 flex flex-col">
              {drafts.data.items.map((draft) => (
                <li key={draft.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(draft.id)}
                    aria-current={draft.id === selectedId ? 'true' : undefined}
                    className="flex w-full flex-col gap-1 rounded-md px-2 py-2 text-left hover:bg-muted aria-[current=true]:bg-muted"
                  >
                    <span className="flex items-start gap-2">
                      <span className="min-w-0 flex-1 truncate text-sm font-medium">{draft.subject}</span>
                      <DraftStatusBadge status={draft.status} />
                    </span>
                    <span className="truncate text-xs text-muted-foreground">
                      {draft.lead.first_name} {draft.lead.last_name}, {draft.lead.company_name} · v{draft.version} ·{' '}
                      {formatRelative(draft.created_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            {drafts.data.total > PAGE_SIZE && (
              <Pagination page={page} pageSize={PAGE_SIZE} total={drafts.data.total} onPageChange={setPage} />
            )}
          </>
        )}
      </CardContent>
    </Card>
  )
}

export default function OutreachPage() {
  const url = useUrlState()
  const draftId = url.get('draft')
  const leadId = url.get('lead')
  const draft = useDraft(draftId)

  const select = (id: string | undefined) => url.set({ draft: id, lead: undefined })

  return (
    <>
      <PageHeader
        title="Outreach"
        description="Personalised email drafts grounded in CRM data. Edit, regenerate, copy and approve; nothing is sent automatically."
        actions={
          draftId && (
            <Button variant="outline" onClick={() => select(undefined)}>
              <Plus /> New draft
            </Button>
          )
        }
      />
      <PageBody>
        <AINotice feature="Outreach generation" />
        <div className="grid gap-6 xl:grid-cols-[22rem_minmax(0,1fr)]">
          <DraftList selectedId={draftId} onSelect={select} />
          <div className="min-w-0">
            {!draftId ? (
              <GenerateForm key={leadId ?? 'new'} initialLeadId={leadId} onCreated={(created) => select(created.id)} />
            ) : draft.isError ? (
              <ErrorState error={draft.error} />
            ) : draft.data ? (
              <DraftEditor draft={draft.data} onSelect={select} />
            ) : draft.isPending ? (
              <LoadingRows rows={8} />
            ) : (
              <EmptyState title="Draft not found" />
            )}
          </div>
        </div>
      </PageBody>
    </>
  )
}
