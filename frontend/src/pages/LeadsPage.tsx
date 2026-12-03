import { ArrowDown, ArrowUp, ArrowUpDown, Plus, Search, Upload, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { useCompanyFacets } from '@/api/companies'
import { useBulkLeads, useBulkScore, useLeads, type LeadListParams } from '@/api/leads'
import { useUsers } from '@/api/users'
import { useAuth } from '@/auth/context'
import { ScoreBadge, StageBadge } from '@/components/common/badges'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { OptionSelect } from '@/components/common/OptionSelect'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { EmptyState, ErrorState, LoadingRows } from '@/components/common/states'
import { UNASSIGNED, UserSelect } from '@/components/common/UserSelect'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { ImportLeadsDialog } from '@/features/leads/ImportLeadsDialog'
import { LeadFormDialog } from '@/features/leads/LeadFormDialog'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'
import { useUrlState } from '@/hooks/useUrlState'
import { errorMessage } from '@/lib/api/client'
import type { LeadStage } from '@/lib/api/types'
import { formatDate, fullName } from '@/lib/format'
import { LEAD_SOURCES, LEAD_STAGES, QUALIFICATIONS } from '@/lib/labels'

const PAGE_SIZE = 25
type Sort = NonNullable<LeadListParams['sort']>
type SortField = 'last_name' | 'company' | 'latest_score' | 'created_at'
const SORT_FIELDS: SortField[] = ['last_name', 'company', 'latest_score', 'created_at']
const SORTS: Sort[] = SORT_FIELDS.flatMap((field): Sort[] => [field, `-${field}`])

function SortHeader({
  field,
  label,
  sort,
  onSort,
  className,
}: {
  field: SortField
  label: string
  sort: Sort
  onSort: (sort: Sort) => void
  className?: string
}) {
  const active = sort === field || sort === `-${field}`
  const descending = sort === `-${field}`
  const Icon = !active ? ArrowUpDown : descending ? ArrowDown : ArrowUp
  return (
    <TableHead className={className} aria-sort={active ? (descending ? 'descending' : 'ascending') : 'none'}>
      <button
        type="button"
        className="inline-flex items-center gap-1 hover:text-foreground"
        onClick={() => onSort(active && !descending ? `-${field}` : field)}
      >
        {label}
        <Icon className="size-3.5 opacity-60" aria-hidden />
      </button>
    </TableHead>
  )
}

function BulkBar({ selected, onDone }: { selected: string[]; onDone: () => void }) {
  const { isManager } = useAuth()
  const bulk = useBulkLeads()
  const score = useBulkScore()
  const [stage, setStage] = useState<LeadStage | undefined>()
  const [owner, setOwner] = useState<string | null>(null)

  async function run(action: () => Promise<{ affected?: number; scored?: number }>, message: (n: number) => string) {
    try {
      const result = await action()
      toast.success(message(result.affected ?? result.scored ?? 0))
      onDone()
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-muted/40 px-3 py-2 text-sm">
      <span className="font-medium">{selected.length} selected</span>
      <div className="mx-1 h-4 w-px bg-border" />
      <div className="flex items-center gap-1.5">
        <OptionSelect
          aria-label="Move selected leads to stage"
          value={stage}
          onChange={setStage}
          options={LEAD_STAGES}
          placeholder="Move to stage…"
          className="h-7 w-44"
        />
        <Button
          size="sm"
          variant="outline"
          disabled={!stage || bulk.isPending}
          onClick={() =>
            stage &&
            void run(
              () => bulk.mutateAsync({ action: 'update_stage', lead_ids: selected, stage }),
              (n) => `Moved ${n} lead(s)`,
            )
          }
        >
          Apply
        </Button>
      </div>
      {isManager && (
        <div className="flex items-center gap-1.5">
          <div className="w-44">
            <UserSelect aria-label="Assign selected leads to" value={owner} onChange={setOwner} allowUnassigned />
          </div>
          <Button
            size="sm"
            variant="outline"
            disabled={bulk.isPending}
            onClick={() =>
              void run(
                () => bulk.mutateAsync({ action: 'assign_owner', lead_ids: selected, owner_id: owner }),
                (n) => `Reassigned ${n} lead(s)`,
              )
            }
          >
            Assign
          </Button>
        </div>
      )}
      <Button
        size="sm"
        variant="outline"
        disabled={score.isPending}
        onClick={() => void run(() => score.mutateAsync(selected), (n) => `Scored ${n} lead(s) with the rules model`)}
      >
        Score (rules)
      </Button>
      {isManager && (
        <ConfirmDialog
          trigger={
            <Button size="sm" variant="destructive" disabled={bulk.isPending}>
              Delete
            </Button>
          }
          title={`Delete ${selected.length} lead(s)?`}
          description="This permanently removes the leads with their scores, drafts and tasks. It cannot be undone."
          confirmLabel="Delete leads"
          onConfirm={() =>
            void run(
              () => bulk.mutateAsync({ action: 'delete', lead_ids: selected }),
              (n) => `Deleted ${n} lead(s)`,
            )
          }
        />
      )}
      <Button size="sm" variant="ghost" className="ml-auto" onClick={onDone}>
        Clear selection
      </Button>
    </div>
  )
}

export default function LeadsPage() {
  const { isManager } = useAuth()
  const url = useUrlState()
  const { data: facets } = useCompanyFacets()
  const { data: users = [] } = useUsers()
  const [search, setSearch] = useState(url.get('q') ?? '')
  const q = useDebouncedValue(search)
  const [selected, setSelected] = useState<string[]>([])

  // Push the debounced search into the URL (and back to page 1) once typing pauses.
  const [lastQ, setLastQ] = useState(q)
  if (q !== lastQ) {
    setLastQ(q)
    url.set({ q })
  }

  const owner = url.get('owner')
  const sort = url.oneOf('sort', SORTS) ?? '-created_at'
  const params: LeadListParams = {
    q: url.get('q'),
    stage: url.allOf('stage', LEAD_STAGES),
    qualification: url.oneOf('qualification', QUALIFICATIONS),
    source: url.oneOf('source', LEAD_SOURCES),
    industry: url.get('industry'),
    country: url.get('country'),
    owner_id: owner && owner !== UNASSIGNED ? owner : undefined,
    unassigned: owner === UNASSIGNED,
    sort,
    page: url.page,
    page_size: PAGE_SIZE,
  }
  const leads = useLeads(params)
  const items = leads.data?.items ?? []
  const pageIds = items.map((lead) => lead.id)
  const allSelected = pageIds.length > 0 && pageIds.every((id) => selected.includes(id))
  const hasFilters = ['q', 'stage', 'qualification', 'source', 'industry', 'country', 'owner'].some(
    (key) => url.get(key) !== undefined,
  )

  function toggle(id: string, checked: boolean) {
    setSelected((current) => (checked ? [...current, id] : current.filter((value) => value !== id)))
  }

  return (
    <>
      <PageHeader
        title="Leads"
        description="Search, filter and work your contacts."
        actions={
          <>
            {isManager && (
              <ImportLeadsDialog
                trigger={
                  <Button variant="outline">
                    <Upload aria-hidden /> Import CSV
                  </Button>
                }
              />
            )}
            <LeadFormDialog
              trigger={
                <Button>
                  <Plus aria-hidden /> New lead
                </Button>
              }
            />
          </>
        }
      />
      <PageBody>
        <div className="flex flex-col gap-3">
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
            <div className="relative sm:col-span-2 lg:col-span-2">
              <Search className="pointer-events-none absolute top-2 left-2.5 size-4 text-muted-foreground" aria-hidden />
              <Input
                className="pl-8"
                placeholder="Search name, email or company"
                aria-label="Search leads"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
            <OptionSelect
              aria-label="Stage"
              value={url.oneOf('stage', LEAD_STAGES)}
              onChange={(stage) => url.set({ stage })}
              options={LEAD_STAGES}
              allLabel="All stages"
            />
            <OptionSelect
              aria-label="Qualification"
              value={params.qualification ?? undefined}
              onChange={(qualification) => url.set({ qualification })}
              options={QUALIFICATIONS.map((option) => ({ ...option, label: `${option.label} fit` }))}
              allLabel="Any qualification"
            />
            <OptionSelect
              aria-label="Industry"
              value={params.industry ?? undefined}
              onChange={(industry) => url.set({ industry })}
              options={(facets?.industries ?? []).map((value) => ({ value, label: value }))}
              allLabel="All industries"
            />
            <OptionSelect
              aria-label="Source"
              value={params.source ?? undefined}
              onChange={(source) => url.set({ source })}
              options={LEAD_SOURCES}
              allLabel="All sources"
            />
            <OptionSelect
              aria-label="Owner"
              value={owner}
              onChange={(value) => url.set({ owner: value })}
              options={[
                { value: UNASSIGNED, label: 'Unassigned' },
                ...users.map((user) => ({ value: user.id, label: user.full_name })),
              ]}
              allLabel="Any owner"
            />
          </div>
          {hasFilters && (
            <div>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setSearch('')
                  url.set({
                    q: undefined,
                    stage: undefined,
                    qualification: undefined,
                    source: undefined,
                    industry: undefined,
                    country: undefined,
                    owner: undefined,
                  })
                }}
              >
                <X aria-hidden /> Clear filters
              </Button>
            </div>
          )}
        </div>

        {selected.length > 0 && <BulkBar selected={selected} onDone={() => setSelected([])} />}

        {leads.isError ? (
          <ErrorState error={leads.error} onRetry={() => void leads.refetch()} />
        ) : leads.isPending ? (
          <LoadingRows rows={10} />
        ) : items.length === 0 ? (
          <EmptyState
            title={hasFilters ? 'No leads match these filters' : 'No leads yet'}
            description={hasFilters ? 'Try removing a filter or searching for something else.' : 'Create a lead or import a CSV to get started.'}
          />
        ) : (
          <div className="flex flex-col gap-3">
            <div className="overflow-hidden rounded-lg border">
              <Table>
                <TableHeader>
                  <TableRow className="bg-muted/40 hover:bg-muted/40">
                    <TableHead className="w-10">
                      <Checkbox
                        aria-label="Select all on this page"
                        checked={allSelected}
                        onCheckedChange={(checked) =>
                          setSelected((current) =>
                            checked
                              ? Array.from(new Set([...current, ...pageIds]))
                              : current.filter((id) => !pageIds.includes(id)),
                          )
                        }
                      />
                    </TableHead>
                    <SortHeader field="last_name" label="Name" sort={sort} onSort={(value) => url.set({ sort: value })} />
                    <SortHeader field="company" label="Company" sort={sort} onSort={(value) => url.set({ sort: value })} />
                    <TableHead className="hidden lg:table-cell">Title</TableHead>
                    <TableHead>Stage</TableHead>
                    <SortHeader field="latest_score" label="Score" sort={sort} onSort={(value) => url.set({ sort: value })} />
                    <TableHead className="hidden md:table-cell">Owner</TableHead>
                    <SortHeader
                      field="created_at"
                      label="Created"
                      sort={sort}
                      onSort={(value) => url.set({ sort: value })}
                      className="hidden xl:table-cell"
                    />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((lead) => (
                    <TableRow key={lead.id} data-state={selected.includes(lead.id) ? 'selected' : undefined}>
                      <TableCell>
                        <Checkbox
                          aria-label={`Select ${fullName(lead)}`}
                          checked={selected.includes(lead.id)}
                          onCheckedChange={(checked) => toggle(lead.id, checked === true)}
                        />
                      </TableCell>
                      <TableCell className="max-w-56">
                        <Link to={`/leads/${lead.id}`} className="block truncate font-medium hover:underline">
                          {fullName(lead)}
                        </Link>
                        <span className="block truncate text-xs text-muted-foreground">{lead.email}</span>
                      </TableCell>
                      <TableCell className="max-w-52">
                        <Link to={`/companies/${lead.company.id}`} className="block truncate hover:underline">
                          {lead.company.name}
                        </Link>
                        <span className="block truncate text-xs text-muted-foreground">
                          {[lead.company.industry, lead.company.country].filter(Boolean).join(' · ')}
                        </span>
                      </TableCell>
                      <TableCell className="hidden max-w-52 truncate lg:table-cell">{lead.job_title}</TableCell>
                      <TableCell>
                        <StageBadge stage={lead.stage} />
                      </TableCell>
                      <TableCell>
                        <ScoreBadge score={lead.latest_score} qualification={lead.latest_qualification} />
                      </TableCell>
                      <TableCell className="hidden text-muted-foreground md:table-cell">
                        {lead.owner?.full_name ?? 'Unassigned'}
                      </TableCell>
                      <TableCell className="hidden text-muted-foreground xl:table-cell">{formatDate(lead.created_at)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            <Pagination
              page={url.page}
              pageSize={PAGE_SIZE}
              total={leads.data?.total ?? 0}
              onPageChange={(page) => url.set({ page })}
            />
          </div>
        )}
      </PageBody>
    </>
  )
}
