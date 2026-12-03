import { Plus, Search, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { useCompanies, useCompanyFacets, useCompanySearch, type CompanyListParams } from '@/api/companies'
import { useAuth } from '@/auth/context'
import { useAIConfigured } from '@/hooks/useAIConfigured'
import { OptionSelect } from '@/components/common/OptionSelect'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { StatusBadge } from '@/components/common/StatusBadge'
import { EmptyState, ErrorState, LoadingRows } from '@/components/common/states'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { CompanyFormDialog } from '@/features/companies/CompanyFormDialog'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'
import { useUrlState } from '@/hooks/useUrlState'
import type { CompanyListItem } from '@/lib/api/types'
import { formatNumber, formatPercent } from '@/lib/format'

const PAGE_SIZE = 25
type Sort = NonNullable<CompanyListParams['sort']>

const SORTS: { value: Sort; label: string }[] = [
  { value: 'name', label: 'Name (A–Z)' },
  { value: '-employee_count', label: 'Largest first' },
  { value: 'employee_count', label: 'Smallest first' },
  { value: '-lead_count', label: 'Most leads' },
  { value: '-created_at', label: 'Newest' },
]

function CompanyTable({ companies, similarity }: { companies: (CompanyListItem & { similarity?: number | null })[]; similarity?: boolean }) {
  return (
    <div className="overflow-hidden rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/40 hover:bg-muted/40">
            <TableHead>Company</TableHead>
            <TableHead>Industry</TableHead>
            <TableHead className="hidden md:table-cell">Country</TableHead>
            <TableHead className="hidden sm:table-cell">Employees</TableHead>
            <TableHead className="hidden lg:table-cell">Revenue</TableHead>
            <TableHead className="text-right">Leads</TableHead>
            {similarity && <TableHead className="text-right">Match</TableHead>}
          </TableRow>
        </TableHeader>
        <TableBody>
          {companies.map((company) => (
            <TableRow key={company.id}>
              <TableCell className="max-w-64">
                <Link to={`/companies/${company.id}`} className="block truncate font-medium hover:underline">
                  {company.name}
                </Link>
                <span className="block truncate text-xs text-muted-foreground">{company.domain}</span>
              </TableCell>
              <TableCell>{company.industry ?? '—'}</TableCell>
              <TableCell className="hidden md:table-cell">{company.country ?? '—'}</TableCell>
              <TableCell className="hidden tabular-nums sm:table-cell">
                {company.employee_count ? formatNumber(company.employee_count) : (company.employee_range ?? '—')}
              </TableCell>
              <TableCell className="hidden lg:table-cell">{company.revenue_range ?? '—'}</TableCell>
              <TableCell className="text-right tabular-nums">{company.lead_count}</TableCell>
              {similarity && (
                <TableCell className="text-right tabular-nums">
                  {company.similarity !== null && company.similarity !== undefined ? formatPercent(company.similarity) : '—'}
                </TableCell>
              )}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

function BrowseCompanies() {
  const url = useUrlState()
  const { data: facets } = useCompanyFacets()
  const [search, setSearch] = useState(url.get('q') ?? '')
  const q = useDebouncedValue(search)
  const [lastQ, setLastQ] = useState(q)
  if (q !== lastQ) {
    setLastQ(q)
    url.set({ q })
  }
  const params: CompanyListParams = {
    q: url.get('q'),
    industry: url.get('industry'),
    country: url.get('country'),
    sort: url.oneOf('sort', SORTS) ?? 'name',
    page: url.page,
    page_size: PAGE_SIZE,
  }
  const companies = useCompanies(params)

  return (
    <>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
        <div className="relative sm:col-span-2">
          <Search className="pointer-events-none absolute top-2 left-2.5 size-4 text-muted-foreground" aria-hidden />
          <Input
            className="pl-8"
            placeholder="Search name or domain"
            aria-label="Search companies"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <OptionSelect
          aria-label="Industry"
          value={params.industry ?? undefined}
          onChange={(industry) => url.set({ industry })}
          options={(facets?.industries ?? []).map((value) => ({ value, label: value }))}
          allLabel="All industries"
        />
        <OptionSelect
          aria-label="Country"
          value={params.country ?? undefined}
          onChange={(country) => url.set({ country })}
          options={(facets?.countries ?? []).map((value) => ({ value, label: value }))}
          allLabel="All countries"
        />
        <OptionSelect aria-label="Sort" value={params.sort} onChange={(sort) => url.set({ sort })} options={SORTS} />
      </div>
      {companies.isError ? (
        <ErrorState error={companies.error} onRetry={() => void companies.refetch()} />
      ) : companies.isPending ? (
        <LoadingRows rows={10} />
      ) : companies.data.items.length === 0 ? (
        <EmptyState title="No companies match" description="Try a different search or filter." />
      ) : (
        <>
          <CompanyTable companies={companies.data.items} />
          <Pagination page={url.page} pageSize={PAGE_SIZE} total={companies.data.total} onPageChange={(page) => url.set({ page })} />
        </>
      )}
    </>
  )
}

function SemanticSearch() {
  const [input, setInput] = useState('')
  const [query, setQuery] = useState('')
  const aiConfigured = useAIConfigured()
  const results = useCompanySearch(query)

  return (
    <>
      <form
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          setQuery(input.trim())
        }}
      >
        <Input
          aria-label="Describe the kind of company"
          placeholder="e.g. mid-sized logistics firms struggling with manual invoice processing"
          value={input}
          onChange={(event) => setInput(event.target.value)}
        />
        <Button type="submit" disabled={!input.trim()}>
          <Sparkles /> Search
        </Button>
      </form>
      {aiConfigured === false && !results.data && (
        <p className="text-sm text-muted-foreground">
          No embedding provider is configured, so this search falls back to keyword matching.
        </p>
      )}
      {results.isError && <ErrorState error={results.error} />}
      {results.isFetching && <LoadingRows rows={5} />}
      {results.data && !results.isFetching && (
        <>
          {results.data.notice && (
            <Alert>
              <AlertDescription>{results.data.notice}</AlertDescription>
            </Alert>
          )}
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            Mode: <StatusBadge tone={results.data.mode === 'semantic' ? 'accent' : 'neutral'}>{results.data.mode}</StatusBadge>
          </div>
          {results.data.items.length === 0 ? (
            <EmptyState title="No matching companies" />
          ) : (
            <CompanyTable companies={results.data.items} similarity={results.data.mode === 'semantic'} />
          )}
        </>
      )}
    </>
  )
}

export default function CompaniesPage() {
  const { isManager } = useAuth()
  const [mode, setMode] = useState<'browse' | 'semantic'>('browse')
  return (
    <>
      <PageHeader
        title="Companies"
        description="Company profiles from the CRM dataset, with their leads and insights."
        actions={
          isManager && (
            <CompanyFormDialog
              trigger={
                <Button>
                  <Plus /> New company
                </Button>
              }
            />
          )
        }
      />
      <PageBody>
        <Tabs value={mode} onValueChange={(value) => setMode(value as 'browse' | 'semantic')}>
          <TabsList>
            <TabsTrigger value="browse">Browse</TabsTrigger>
            <TabsTrigger value="semantic">Describe a company</TabsTrigger>
          </TabsList>
        </Tabs>
        {mode === 'browse' ? <BrowseCompanies /> : <SemanticSearch />}
      </PageBody>
    </>
  )
}
