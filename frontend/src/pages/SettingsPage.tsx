import { Loader2, RefreshCw } from 'lucide-react'
import { useTheme } from '@/theme/context'
import { toast } from 'sonner'

import { useAIStatus, useRefreshEmbeddings } from '@/api/overview'
import { useAuth } from '@/auth/context'
import { DetailItem } from '@/components/common/Field'
import { OptionSelect } from '@/components/common/OptionSelect'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { StatusBadge } from '@/components/common/StatusBadge'
import { ErrorState, LoadingRows } from '@/components/common/states'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ScoringProfileEditor } from '@/features/settings/ScoringProfileEditor'
import { UserManagement } from '@/features/settings/UserManagement'
import { useUrlState } from '@/hooks/useUrlState'
import { errorMessage } from '@/lib/api/client'
import { formatNumber, formatUsd } from '@/lib/format'
import { ROLES, labelFor } from '@/lib/labels'

function AccountSettings() {
  const { user } = useAuth()
  const { theme, setTheme } = useTheme()
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Account</CardTitle>
          <CardDescription>Ask an admin to change your name or role.</CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-2 gap-4">
            <DetailItem label="Name">{user?.full_name}</DetailItem>
            <DetailItem label="Email">{user?.email}</DetailItem>
            <DetailItem label="Role">{labelFor(ROLES, user?.role)}</DetailItem>
          </dl>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Appearance</CardTitle>
        </CardHeader>
        <CardContent>
          <OptionSelect
            aria-label="Theme"
            className="w-48"
            value={theme}
            onChange={(value) => setTheme(value ?? 'system')}
            options={[
              { value: 'system', label: 'Match system' },
              { value: 'light', label: 'Light' },
              { value: 'dark', label: 'Dark' },
            ]}
          />
        </CardContent>
      </Card>
    </div>
  )
}

function AIProviderSettings() {
  const { isAdmin } = useAuth()
  const status = useAIStatus()
  const refresh = useRefreshEmbeddings()

  if (status.isError) return <ErrorState error={status.error} onRetry={() => void status.refetch()} />
  if (!status.data) return <LoadingRows rows={4} />
  const data = status.data
  const coverage = data.companies_total ? (data.companies_with_embeddings / data.companies_total) * 100 : 0

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            LLM provider
            <StatusBadge tone={data.configured ? 'success' : 'warning'}>{data.configured ? 'Configured' : 'Not configured'}</StatusBadge>
          </CardTitle>
          <CardDescription>
            Set through backend environment variables (<code className="font-mono">LLM_API_KEY</code>,{' '}
            <code className="font-mono">LLM_BASE_URL</code>, <code className="font-mono">LLM_MODEL</code>). Keys never reach the browser.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-2 gap-4">
            <DetailItem label="Endpoint host">{data.provider_host ?? '—'}</DetailItem>
            <DetailItem label="Chat model">{data.chat_model}</DetailItem>
            <DetailItem label="Structured output">{data.structured_output_mode}</DetailItem>
            <DetailItem label="Embedding model">
              {data.embedding_model} ({data.embedding_dim} dims)
            </DetailItem>
          </dl>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Semantic search index</CardTitle>
          <CardDescription>Company embeddings used by "Describe a company" search and the agent.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div className="flex flex-col gap-2">
            <div className="flex justify-between text-sm">
              <span>Companies embedded</span>
              <span className="tabular-nums">
                {formatNumber(data.companies_with_embeddings)} / {formatNumber(data.companies_total)}
              </span>
            </div>
            <Progress value={coverage} aria-label="Embedding coverage" />
          </div>
          {isAdmin ? (
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={!data.configured || refresh.isPending}
                onClick={() =>
                  refresh.mutate(true, {
                    onSuccess: (result) =>
                      toast.success(`Embedded ${result.embedded} compan${result.embedded === 1 ? 'y' : 'ies'} (${formatUsd(result.cost_usd)})`),
                    onError: (error) => toast.error(errorMessage(error)),
                  })
                }
              >
                {refresh.isPending ? <Loader2 className="animate-spin" /> : <RefreshCw />} Embed missing companies
              </Button>
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">Only admins can rebuild the index, since it spends provider credits.</p>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

const TABS = ['scoring', 'account', 'ai', 'users'] as const
type Tab = (typeof TABS)[number]

export default function SettingsPage() {
  const { isAdmin } = useAuth()
  const url = useUrlState()
  const requested = url.oneOf('tab', TABS)
  const tab: Tab = requested && (requested !== 'users' || isAdmin) ? requested : 'scoring'

  return (
    <>
      <PageHeader title="Settings" description="Scoring criteria, AI provider status, your account and team access." />
      <PageBody>
        <Tabs value={tab} onValueChange={(value) => url.set({ tab: value })}>
          <TabsList>
            <TabsTrigger value="scoring">Lead scoring</TabsTrigger>
            <TabsTrigger value="ai">AI provider</TabsTrigger>
            <TabsTrigger value="account">Account</TabsTrigger>
            {isAdmin && <TabsTrigger value="users">Users</TabsTrigger>}
          </TabsList>
          <TabsContent value="scoring" className="mt-4">
            <ScoringProfileEditor />
          </TabsContent>
          <TabsContent value="ai" className="mt-4">
            <AIProviderSettings />
          </TabsContent>
          <TabsContent value="account" className="mt-4">
            <AccountSettings />
          </TabsContent>
          {isAdmin && (
            <TabsContent value="users" className="mt-4">
              <UserManagement />
            </TabsContent>
          )}
        </Tabs>
      </PageBody>
    </>
  )
}
