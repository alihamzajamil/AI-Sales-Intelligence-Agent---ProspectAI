import { ArrowLeft, Database, Pencil, Sparkles } from 'lucide-react'
import { Link, useParams } from 'react-router'

import { useCompany } from '@/api/companies'
import { useLeads } from '@/api/leads'
import { useAuth } from '@/auth/context'
import { ScoreBadge, StageBadge } from '@/components/common/badges'
import { DetailItem } from '@/components/common/Field'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { StatusBadge } from '@/components/common/StatusBadge'
import { ErrorState, LoadingRows } from '@/components/common/states'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { CompanyFormDialog } from '@/features/companies/CompanyFormDialog'
import type { CompanyInsight, CompanyRead } from '@/lib/api/types'
import { formatDateTime, formatNumber, fullName } from '@/lib/format'
import { humanize } from '@/lib/labels'

function InsightList({ insights, empty }: { insights: CompanyInsight[]; empty: string }) {
  if (insights.length === 0) return <p className="text-sm text-muted-foreground">{empty}</p>
  return (
    <ul className="flex flex-col gap-3">
      {insights.map((insight) => (
        <li key={insight.id} className="text-sm">
          <StatusBadge tone="neutral">{humanize(insight.kind)}</StatusBadge>
          <p className="mt-1">{insight.content}</p>
          {insight.provenance === 'ai_generated' && (
            <p className="mt-0.5 text-xs text-muted-foreground">
              {insight.model ?? 'AI'} · {formatDateTime(insight.created_at)}
              {insight.evidence.length > 0 && ` · based on ${insight.evidence.map(String).join(', ')}`}
            </p>
          )}
        </li>
      ))}
    </ul>
  )
}

function Tags({ items }: { items: string[] }) {
  if (items.length === 0) return <span className="text-muted-foreground">—</span>
  return (
    <span className="flex flex-wrap gap-1">
      {items.map((item) => (
        <StatusBadge key={item} tone="neutral">
          {item}
        </StatusBadge>
      ))}
    </span>
  )
}

function Profile({ company }: { company: CompanyRead }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Database className="size-4 text-muted-foreground" aria-hidden /> Company profile
        </CardTitle>
        <CardDescription>Dataset facts ({humanize(company.data_source)} source)</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <dl className="grid grid-cols-2 gap-4 md:grid-cols-3">
          <DetailItem label="Industry">{company.industry ?? '—'}</DetailItem>
          <DetailItem label="Employees">
            {company.employee_count ? formatNumber(company.employee_count) : (company.employee_range ?? '—')}
          </DetailItem>
          <DetailItem label="Revenue">{company.revenue_range ?? '—'}</DetailItem>
          <DetailItem label="Country">{company.country ?? '—'}</DetailItem>
          <DetailItem label="Founded">{company.founded_year ?? '—'}</DetailItem>
          <DetailItem label="Website">
            {company.website ? (
              <a href={company.website} target="_blank" rel="noreferrer noopener" className="hover:underline">
                {company.domain}
              </a>
            ) : (
              company.domain
            )}
          </DetailItem>
        </dl>
        <div>
          <p className="text-xs text-muted-foreground">Business description</p>
          <p className="mt-0.5 text-sm whitespace-pre-line">{company.description ?? '—'}</p>
        </div>
        <dl className="grid gap-4 md:grid-cols-2">
          <DetailItem label="Products and services">
            <Tags items={company.products_services} />
          </DetailItem>
          <DetailItem label="Target customer segments">
            <Tags items={company.target_segments} />
          </DetailItem>
        </dl>
        {company.sales_notes && (
          <div>
            <p className="text-xs text-muted-foreground">Sales notes</p>
            <p className="mt-0.5 text-sm whitespace-pre-line">{company.sales_notes}</p>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function RelatedLeads({ companyId }: { companyId: string }) {
  const leads = useLeads({ company_id: companyId, page_size: 50, sort: '-latest_score' })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Related leads</CardTitle>
        <CardDescription>{leads.data ? `${leads.data.total} contact(s)` : 'Loading…'}</CardDescription>
      </CardHeader>
      <CardContent>
        {leads.isPending ? (
          <LoadingRows rows={3} />
        ) : leads.data?.items.length ? (
          <ul className="divide-y">
            {leads.data.items.map((lead) => (
              <li key={lead.id}>
                <Link to={`/leads/${lead.id}`} className="flex items-center gap-3 py-2 text-sm hover:bg-muted/40">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{fullName(lead)}</span>
                    <span className="block truncate text-xs text-muted-foreground">{lead.job_title}</span>
                  </span>
                  <StageBadge stage={lead.stage} />
                  <ScoreBadge score={lead.latest_score} qualification={lead.latest_qualification} />
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No leads at this company.</p>
        )}
      </CardContent>
    </Card>
  )
}

export default function CompanyDetailPage() {
  const { companyId = '' } = useParams()
  const { isManager } = useAuth()
  const company = useCompany(companyId)

  if (company.isError) {
    return (
      <PageBody>
        <ErrorState error={company.error} onRetry={() => void company.refetch()} />
      </PageBody>
    )
  }
  if (!company.data) {
    return (
      <PageBody>
        <LoadingRows rows={8} />
      </PageBody>
    )
  }
  const data = company.data

  return (
    <>
      <div className="px-4 pt-4 md:px-8">
        <Button variant="ghost" size="sm" asChild className="-ml-2">
          <Link to="/companies">
            <ArrowLeft /> Companies
          </Link>
        </Button>
      </div>
      <PageHeader
        title={data.name}
        description={[data.industry, data.country, data.employee_range && `${data.employee_range} employees`]
          .filter(Boolean)
          .join(' · ')}
        actions={
          isManager && (
            <CompanyFormDialog
              company={data}
              trigger={
                <Button variant="outline">
                  <Pencil /> Edit
                </Button>
              }
            />
          )
        }
      />
      <PageBody>
        <div className="grid gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <div className="flex min-w-0 flex-col gap-6">
            <Profile company={data} />
            <div className="grid gap-6 lg:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <Database className="size-4 text-muted-foreground" aria-hidden /> Verified insights
                  </CardTitle>
                  <CardDescription>Recorded in the dataset</CardDescription>
                </CardHeader>
                <CardContent>
                  <InsightList insights={data.dataset_insights} empty="No dataset insights recorded." />
                </CardContent>
              </Card>
              <Card className="border-dashed">
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <Sparkles className="size-4 text-violet-500" aria-hidden /> AI-generated assumptions
                  </CardTitle>
                  <CardDescription>Inferred by a model; not verified facts</CardDescription>
                </CardHeader>
                <CardContent>
                  <InsightList insights={data.ai_generated_insights} empty="No AI-generated insights yet." />
                </CardContent>
              </Card>
            </div>
          </div>
          <RelatedLeads companyId={data.id} />
        </div>
      </PageBody>
    </>
  )
}
