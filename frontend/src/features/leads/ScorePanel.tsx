import { Loader2, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { useLeadScores, useScoreLead } from '@/api/leads'
import { useAIConfigured } from '@/hooks/useAIConfigured'
import { ScoreBadge } from '@/components/common/badges'
import { StatusBadge } from '@/components/common/StatusBadge'
import { EmptyState, ErrorState, LoadingRows } from '@/components/common/states'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { errorMessage } from '@/lib/api/client'
import type { CriterionResult, LeadScore, ScoringMethod } from '@/lib/api/types'
import { formatDateTime, formatPercent, formatUsd } from '@/lib/format'
import { humanize } from '@/lib/labels'

const CRITERIA: Record<CriterionResult['criterion'], string> = {
  industry_fit: 'Industry fit',
  company_size: 'Company size',
  title_relevance: 'Job title relevance',
  purchasing_power: 'Purchasing power',
  geography: 'Geography',
  business_need: 'Business need',
  product_fit: 'Product fit',
}

const AI_STATUS_TEXT: Record<LeadScore['ai_status'], string | null> = {
  ok: null,
  not_used: null,
  unavailable:
    'The AI assessment failed, so this score uses the rule criteria only. AI criteria are excluded rather than guessed.',
}

function SignalList({ title, items, tone }: { title: string; items: string[]; tone: 'success' | 'danger' | 'neutral' }) {
  if (items.length === 0) return null
  const dot = { success: 'bg-emerald-500', danger: 'bg-rose-500', neutral: 'bg-muted-foreground/50' }[tone]
  return (
    <div>
      <p className="mb-1.5 text-xs font-medium text-muted-foreground">{title}</p>
      <ul className="flex flex-col gap-1 text-sm">
        {items.map((item, index) => (
          <li key={index} className="flex gap-2">
            <span className={`mt-1.5 size-1.5 shrink-0 rounded-full ${dot}`} aria-hidden />
            {item}
          </li>
        ))}
      </ul>
    </div>
  )
}

function Breakdown({ breakdown }: { breakdown: CriterionResult[] }) {
  return (
    <div className="overflow-x-auto rounded-md border">
      <table className="w-full text-sm">
        <caption className="sr-only">Score breakdown by criterion</caption>
        <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
          <tr>
            <th className="px-3 py-2 font-medium">Criterion</th>
            <th className="px-3 py-2 font-medium">Source</th>
            <th className="px-3 py-2 text-right font-medium">Value</th>
            <th className="px-3 py-2 text-right font-medium">Weight</th>
            <th className="px-3 py-2 text-right font-medium">Points</th>
          </tr>
        </thead>
        <tbody>
          {breakdown.map((item) => (
            <tr key={item.criterion} className="border-t align-top">
              <td className="px-3 py-2">
                <p className="font-medium">{CRITERIA[item.criterion]}</p>
                <p className="text-xs text-muted-foreground">{item.rationale}</p>
                {item.evidence && item.evidence.length > 0 && (
                  <p className="mt-1 text-xs text-muted-foreground italic">Evidence: {item.evidence.join('; ')}</p>
                )}
              </td>
              <td className="px-3 py-2">
                <StatusBadge tone={item.source === 'ai' ? 'accent' : 'neutral'}>{item.source === 'ai' ? 'AI' : 'Rules'}</StatusBadge>
              </td>
              <td className="px-3 py-2 text-right tabular-nums">
                {item.status === 'scored' && item.value !== null ? (
                  formatPercent(item.value)
                ) : (
                  <span className="text-xs text-muted-foreground">{humanize(item.status)}</span>
                )}
              </td>
              <td className="px-3 py-2 text-right text-muted-foreground tabular-nums">{item.weight}</td>
              <td className="px-3 py-2 text-right font-medium tabular-nums">{item.contribution.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ScoreDetail({ score }: { score: LeadScore }) {
  const aiWarning = AI_STATUS_TEXT[score.ai_status]
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-4xl font-semibold tracking-tight tabular-nums">{score.score}</span>
        <div className="flex flex-col items-start gap-1">
          <ScoreBadge score={score.score} qualification={score.qualification} />
          <span className="text-xs text-muted-foreground">
            {humanize(score.method)} · profile v{score.profile_version} · {formatDateTime(score.created_at)}
          </span>
        </div>
        {score.data_coverage !== null && (
          <span className="ml-auto text-xs text-muted-foreground">Data coverage {formatPercent(score.data_coverage)}</span>
        )}
      </div>
      {aiWarning && (
        <Alert>
          <AlertDescription>
            {aiWarning}
            {score.ai_error && ` (${humanize(score.ai_error)})`}
          </AlertDescription>
        </Alert>
      )}
      <p className="text-sm">{score.reasoning}</p>
      <div className="rounded-md bg-muted/50 px-3 py-2 text-sm">
        <span className="font-medium">Recommended action: </span>
        {score.recommended_action}
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <SignalList title="Positive signals" items={score.positive_signals} tone="success" />
        <SignalList title="Negative signals" items={score.negative_signals} tone="danger" />
        <SignalList title="Missing information" items={score.missing_information} tone="neutral" />
      </div>
      <Breakdown breakdown={score.breakdown} />
      {score.model && (
        <p className="text-xs text-muted-foreground">
          Model {score.model} · {score.input_tokens ?? 0} in / {score.output_tokens ?? 0} out tokens · {formatUsd(score.cost_usd)}
          {score.latency_ms !== null && ` · ${score.latency_ms} ms`}
        </p>
      )}
    </div>
  )
}

/** Latest score with its explanation, score history, and buttons to rescore. */
export function ScorePanel({ leadId }: { leadId: string }) {
  const scores = useLeadScores(leadId)
  const scoreLead = useScoreLead(leadId)
  const aiConfigured = useAIConfigured()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const history = scores.data ?? []
  const shown = history.find((score) => score.id === selectedId) ?? history[0]

  async function rescore(method: ScoringMethod) {
    try {
      const result = await scoreLead.mutateAsync(method)
      setSelectedId(result.id)
      toast.success(`Scored ${result.score} (${result.qualification})`)
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  const aiButton = (
    <Button size="sm" disabled={!aiConfigured || scoreLead.isPending} onClick={() => void rescore('hybrid')}>
      {scoreLead.isPending && scoreLead.variables === 'hybrid' ? <Loader2 className="animate-spin" /> : <Sparkles />}
      AI score
    </Button>
  )

  return (
    <Card>
      <CardHeader>
        <CardTitle>Lead score</CardTitle>
        <CardDescription>Rules for objective criteria, AI for business need and product fit.</CardDescription>
        <CardAction className="flex gap-2">
          <Button size="sm" variant="outline" disabled={scoreLead.isPending} onClick={() => void rescore('rules')}>
            {scoreLead.isPending && scoreLead.variables === 'rules' && <Loader2 className="animate-spin" />}
            Rules score
          </Button>
          {aiConfigured === false ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <span tabIndex={0}>{aiButton}</span>
              </TooltipTrigger>
              <TooltipContent>AI provider not configured</TooltipContent>
            </Tooltip>
          ) : (
            aiButton
          )}
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-6">
        {scores.isError ? (
          <ErrorState error={scores.error} onRetry={() => void scores.refetch()} />
        ) : scores.isPending ? (
          <LoadingRows rows={4} />
        ) : !shown ? (
          <EmptyState title="Not scored yet" description="Run a rules or AI score to see how this lead fits your profile." />
        ) : (
          <>
            <ScoreDetail score={shown} />
            {history.length > 1 && (
              <div>
                <p className="mb-2 text-xs font-medium text-muted-foreground">Score history</p>
                <ul className="flex flex-col divide-y rounded-md border text-sm">
                  {history.map((score) => (
                    <li key={score.id}>
                      <button
                        type="button"
                        onClick={() => setSelectedId(score.id)}
                        aria-current={score.id === shown.id}
                        className="flex w-full items-center gap-3 px-3 py-2 text-left hover:bg-muted/50 aria-[current=true]:bg-muted"
                      >
                        <span className="w-8 font-medium tabular-nums">{score.score}</span>
                        <span className="text-muted-foreground">{humanize(score.method)}</span>
                        <span className="text-muted-foreground">v{score.profile_version}</span>
                        <span className="ml-auto text-xs text-muted-foreground">{formatDateTime(score.created_at)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  )
}
