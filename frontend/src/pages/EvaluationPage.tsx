import { useState } from 'react'

import { useEvaluationResults, useEvaluationRuns } from '@/api/evaluations'
import { OptionSelect } from '@/components/common/OptionSelect'
import { PageBody, PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { StatusBadge } from '@/components/common/StatusBadge'
import { EmptyState, ErrorState, LoadingRows } from '@/components/common/states'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import type { EvaluationRun } from '@/lib/api/types'
import { formatDateTime, formatNumber, formatPercent, formatUsd } from '@/lib/format'
import { humanize } from '@/lib/labels'
import { cn } from '@/lib/utils'

// Metric shapes written by the backend evaluation runner (backend/evaluation/suites/scoring.py).
interface Confusion {
  tp: number
  fp: number
  tn: number
  fn: number
}
interface Interval {
  low: number
  high: number
}
interface CalibrationBin {
  low: number
  high: number
  count: number
  observed_rate: number | null
  mean_predicted: number | null
}
interface ScoringMetrics {
  scored_items: number
  excluded_items: number
  excluded_reasons: string[]
  classification: {
    precision: number | null
    recall: number | null
    f1: number | null
    accuracy: number | null
    confusion: Confusion
    precision_ci: Interval | null
    recall_ci: Interval | null
  }
  calibration: { brier: number | null; expected_calibration_error: number | null; bins: CalibrationBin[] }
  subsets: Record<string, { items: number; accuracy: number | null; confusion: Confusion }>
  false_positive_conditions: Record<string, number>
  injection_false_positives: number
  total_input_tokens: number
  total_output_tokens: number
  total_cost_usd: string
  mean_latency_ms: number
}

// The dataset's labelling rule (docs/EVALUATION.md): a lead is qualified only if all five hold.
const CONDITIONS: Record<string, string> = {
  '1': 'Industry is a target or adjacent industry',
  '2': 'Headcount is 200–5,000',
  '3': 'Country is a target market',
  '4': 'Finance/ops contact, manager or above',
  '5': 'Genuine need for AP automation',
}

const STRATEGIES = [
  { value: 'rules', label: 'Rules baseline', note: 'Deterministic criteria only' },
  { value: 'ai', label: 'AI only', note: 'LLM rubric criteria only' },
  { value: 'hybrid', label: 'Hybrid', note: 'Rules plus AI rubric, weighted' },
] as const

const strategyOf = (run: EvaluationRun) => String((run.config as { strategy?: string }).strategy ?? 'unknown')
const metricsOf = (run: EvaluationRun) => run.metrics as unknown as ScoringMetrics | null

function interval(ci: Interval | null) {
  return ci ? `${formatPercent(ci.low)}–${formatPercent(ci.high)}` : null
}

function ComparisonTable({ latest }: { latest: Map<string, EvaluationRun> }) {
  return (
    <div className="overflow-x-auto rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/40 hover:bg-muted/40">
            <TableHead>Strategy</TableHead>
            <TableHead className="text-right">Precision</TableHead>
            <TableHead className="text-right">Recall</TableHead>
            <TableHead className="text-right">F1</TableHead>
            <TableHead className="text-right">Accuracy</TableHead>
            <TableHead className="text-right">Brier</TableHead>
            <TableHead className="text-right">ECE</TableHead>
            <TableHead className="text-right">Items</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {STRATEGIES.map((strategy) => {
            const run = latest.get(strategy.value)
            const metrics = run && metricsOf(run)
            if (!run || !metrics || run.status !== 'completed' || !metrics.scored_items) {
              return (
                <TableRow key={strategy.value}>
                  <TableCell>
                    <p className="font-medium">{strategy.label}</p>
                    <p className="text-xs text-muted-foreground">{strategy.note}</p>
                  </TableCell>
                  <TableCell colSpan={7} className="text-sm text-muted-foreground">
                    Not run. {strategy.value === 'rules' ? 'Run the evaluation CLI.' : 'Needs an LLM provider; no numbers are estimated.'}
                  </TableCell>
                </TableRow>
              )
            }
            const c = metrics.classification
            return (
              <TableRow key={strategy.value}>
                <TableCell>
                  <p className="font-medium">{strategy.label}</p>
                  <p className="text-xs text-muted-foreground">{strategy.note}</p>
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatPercent(c.precision, 1)}
                  {interval(c.precision_ci) && <span className="block text-xs text-muted-foreground">{interval(c.precision_ci)}</span>}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatPercent(c.recall, 1)}
                  {interval(c.recall_ci) && <span className="block text-xs text-muted-foreground">{interval(c.recall_ci)}</span>}
                </TableCell>
                <TableCell className="text-right tabular-nums">{c.f1?.toFixed(3) ?? 'n/a'}</TableCell>
                <TableCell className="text-right tabular-nums">{formatPercent(c.accuracy, 1)}</TableCell>
                <TableCell className="text-right tabular-nums">{metrics.calibration.brier?.toFixed(3) ?? 'n/a'}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {metrics.calibration.expected_calibration_error?.toFixed(3) ?? 'n/a'}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {metrics.scored_items}
                  {metrics.excluded_items > 0 && (
                    <span className="block text-xs text-muted-foreground">{metrics.excluded_items} excluded</span>
                  )}
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}

function ConfusionMatrix({ confusion }: { confusion: Confusion }) {
  const cell = (label: string, value: number, good: boolean) => (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-md p-4',
        good ? 'bg-emerald-500/10 text-emerald-800 dark:text-emerald-300' : 'bg-rose-500/10 text-rose-800 dark:text-rose-300',
      )}
    >
      <span className="text-2xl font-semibold tabular-nums">{value}</span>
      <span className="text-xs">{label}</span>
    </div>
  )
  return (
    <div className="grid grid-cols-[auto_1fr_1fr] gap-2 text-sm">
      <span />
      <span className="text-center text-xs text-muted-foreground">Predicted qualified</span>
      <span className="text-center text-xs text-muted-foreground">Predicted not qualified</span>
      <span className="flex items-center text-xs text-muted-foreground">Actually qualified</span>
      {cell('True positive', confusion.tp, true)}
      {cell('False negative', confusion.fn, false)}
      <span className="flex items-center text-xs text-muted-foreground">Actually not</span>
      {cell('False positive', confusion.fp, false)}
      {cell('True negative', confusion.tn, true)}
    </div>
  )
}

/** Reliability diagram: mean predicted probability (score/100) vs observed qualified rate per bin. */
function CalibrationChart({ bins }: { bins: CalibrationBin[] }) {
  const size = 220
  const pad = 28
  const scale = (value: number) => pad + value * (size - pad * 2)
  const filled = bins.filter((bin) => bin.count > 0 && bin.mean_predicted !== null && bin.observed_rate !== null)
  const maxCount = Math.max(1, ...filled.map((bin) => bin.count))
  return (
    <figure className="flex flex-col items-center gap-2">
      <svg viewBox={`0 0 ${size} ${size}`} className="w-full max-w-64" role="img" aria-label="Calibration: predicted vs observed">
        <rect x={pad} y={pad} width={size - pad * 2} height={size - pad * 2} className="fill-none stroke-border" />
        <line x1={scale(0)} y1={size - scale(0)} x2={scale(1)} y2={size - scale(1)} className="stroke-muted-foreground/50" strokeDasharray="4 4" />
        {filled.map((bin) => (
          <circle
            key={bin.low}
            cx={scale(bin.mean_predicted ?? 0)}
            cy={size - scale(bin.observed_rate ?? 0)}
            r={3 + (bin.count / maxCount) * 6}
            className="fill-sky-500/70 stroke-sky-700"
          >
            <title>{`${bin.low.toFixed(1)}–${bin.high.toFixed(1)}: ${bin.count} items, predicted ${bin.mean_predicted?.toFixed(2)}, observed ${bin.observed_rate?.toFixed(2)}`}</title>
          </circle>
        ))}
        <text x={size / 2} y={size - 6} textAnchor="middle" className="fill-muted-foreground text-[9px]">
          Predicted (score / 100)
        </text>
        <text x={10} y={size / 2} textAnchor="middle" transform={`rotate(-90 10 ${size / 2})`} className="fill-muted-foreground text-[9px]">
          Observed rate
        </text>
      </svg>
      <figcaption className="text-center text-xs text-muted-foreground">
        Points on the dashed line are perfectly calibrated; size shows item count.
      </figcaption>
    </figure>
  )
}

function ScoringRunDetail({ run }: { run: EvaluationRun }) {
  const metrics = metricsOf(run)
  const [failedOnly, setFailedOnly] = useState(true)
  const [page, setPage] = useState(1)
  const results = useEvaluationResults(run.id, failedOnly, page)
  if (!metrics?.classification) return <p className="text-sm text-muted-foreground">This run has no metrics.</p>

  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Confusion matrix</CardTitle>
            <CardDescription>"Qualified" means a high band on the profile's thresholds</CardDescription>
          </CardHeader>
          <CardContent>
            <ConfusionMatrix confusion={metrics.classification.confusion} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Calibration</CardTitle>
            <CardDescription>
              Brier {metrics.calibration.brier?.toFixed(3) ?? 'n/a'} · ECE{' '}
              {metrics.calibration.expected_calibration_error?.toFixed(3) ?? 'n/a'}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <CalibrationChart bins={metrics.calibration.bins} />
          </CardContent>
        </Card>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Accuracy by subset</CardTitle>
            <CardDescription>Edge cases, missing data and prompt-injection records</CardDescription>
          </CardHeader>
          <CardContent>
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-muted-foreground">
                <tr>
                  <th className="pb-2 font-medium">Subset</th>
                  <th className="pb-2 text-right font-medium">Items</th>
                  <th className="pb-2 text-right font-medium">Accuracy</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(metrics.subsets).map(([tag, subset]) => (
                  <tr key={tag} className="border-t">
                    <td className="py-1.5">{humanize(tag)}</td>
                    <td className="py-1.5 text-right tabular-nums">{subset.items}</td>
                    <td className="py-1.5 text-right tabular-nums">{formatPercent(subset.accuracy, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Error analysis</CardTitle>
            <CardDescription>Which labelling conditions the false positives failed</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3 text-sm">
            <ul className="flex flex-col gap-1">
              {Object.entries(metrics.false_positive_conditions)
                .sort(([a], [b]) => Number(a) - Number(b))
                .map(([condition, count]) => (
                  <li key={condition} className="flex justify-between border-b py-1">
                    <span>
                      <span className="text-muted-foreground tabular-nums">#{condition}</span>{' '}
                      {CONDITIONS[condition] ?? 'Unknown condition'}
                    </span>
                    <span className="tabular-nums">{count}</span>
                  </li>
                ))}
            </ul>
            <p>
              Prompt-injection records wrongly predicted qualified:{' '}
              <span className="font-medium">{metrics.injection_false_positives}</span>
            </p>
            <p className="text-muted-foreground">
              Usage: {formatNumber(metrics.total_input_tokens)} input / {formatNumber(metrics.total_output_tokens)} output
              tokens · {formatUsd(metrics.total_cost_usd)} · mean latency {Math.round(metrics.mean_latency_ms)} ms
            </p>
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Per-lead results</CardTitle>
          <CardDescription className="flex items-center gap-2">
            <Switch
              id="failed-only"
              checked={failedOnly}
              onCheckedChange={(checked) => {
                setFailedOnly(checked)
                setPage(1)
              }}
            />
            <Label htmlFor="failed-only" className="font-normal">
              Misclassified only
            </Label>
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {results.isError ? (
            <ErrorState error={results.error} />
          ) : results.isPending ? (
            <LoadingRows rows={5} />
          ) : (
            <>
              <div className="overflow-x-auto rounded-md border">
                <Table>
                  <TableHeader>
                    <TableRow className="bg-muted/40 hover:bg-muted/40">
                      <TableHead>Item</TableHead>
                      <TableHead>Expected</TableHead>
                      <TableHead>Predicted</TableHead>
                      <TableHead className="text-right">Score</TableHead>
                      <TableHead>Tags</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {results.data.items.map((item) => {
                      const expected = (item.expected as { qualified?: boolean } | null)?.qualified
                      const predicted = item.predicted as { qualified?: boolean; qualification?: string } | null
                      const tags = ((item.details as { tags?: string[] } | null)?.tags ?? []).map(humanize)
                      return (
                        <TableRow key={`${item.item_key}-${item.strategy}`}>
                          <TableCell className="font-mono text-xs">{item.item_key}</TableCell>
                          <TableCell>{expected === undefined ? '—' : expected ? 'Qualified' : 'Not qualified'}</TableCell>
                          <TableCell>
                            <span className="flex items-center gap-2">
                              {predicted?.qualified === undefined ? '—' : predicted.qualified ? 'Qualified' : 'Not qualified'}
                              {item.passed === false && <StatusBadge tone="danger">Wrong</StatusBadge>}
                            </span>
                          </TableCell>
                          <TableCell className="text-right tabular-nums">{item.score ?? '—'}</TableCell>
                          <TableCell className="text-xs text-muted-foreground">{tags.join(', ') || '—'}</TableCell>
                        </TableRow>
                      )
                    })}
                  </TableBody>
                </Table>
              </div>
              <Pagination page={page} pageSize={results.data.page_size} total={results.data.total} onPageChange={setPage} />
            </>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

/** Rates are shown as percentages and costs in dollars; everything else as reported. */
function formatMetric(key: string, value: unknown): string {
  if (value === null || value === undefined) return 'n/a'
  if (typeof value === 'number' && key.endsWith('_rate')) return formatPercent(value, 1)
  if (key.endsWith('_usd')) return formatUsd(value as string | number)
  if (typeof value === 'number' && !Number.isInteger(value)) return value.toFixed(2)
  return String(value)
}

function MetricList({ metrics }: { metrics: Record<string, unknown> }) {
  return (
    <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
      {Object.entries(metrics).map(([key, value]) =>
        value !== null && typeof value === 'object' ? (
          <div key={key} className="sm:col-span-2">
            <dt className="text-xs font-medium text-muted-foreground">{humanize(key)}</dt>
            <dd className="mt-1">
              <MetricList metrics={value as Record<string, unknown>} />
            </dd>
          </div>
        ) : (
          <div key={key} className="flex justify-between gap-4 border-b py-1 text-sm">
            <dt className="text-muted-foreground">{humanize(key)}</dt>
            <dd className="tabular-nums">
              {formatMetric(key, value)}
            </dd>
          </div>
        ),
      )}
    </dl>
  )
}

function SuiteCard({ title, description, run }: { title: string; description: string; run: EvaluationRun | undefined }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent>
        {run?.metrics ? (
          <div className="flex flex-col gap-3">
            <p className="text-xs text-muted-foreground">Run {formatDateTime(run.started_at)}</p>
            <MetricList metrics={run.metrics} />
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">
            Not run yet. This suite needs an LLM provider; results appear here after a real run, never estimated.
          </p>
        )}
      </CardContent>
    </Card>
  )
}

export default function EvaluationPage() {
  const scoringRuns = useEvaluationRuns('scoring')
  const outreachRuns = useEvaluationRuns('outreach')
  const agentRuns = useEvaluationRuns('agent')
  const [selectedId, setSelectedId] = useState<string | undefined>()

  const runs = scoringRuns.data?.items ?? []
  // Runs are newest first, so the first one seen per strategy is the latest.
  const latest = new Map<string, EvaluationRun>()
  for (const run of runs) if (!latest.has(strategyOf(run))) latest.set(strategyOf(run), run)
  const selected = runs.find((run) => run.id === selectedId) ?? latest.get('hybrid') ?? latest.get('rules') ?? runs[0]
  const dataset = selected?.dataset

  return (
    <>
      <PageHeader
        title="Evaluation"
        description="Measured AI performance on a labelled dataset. Only numbers from actual runs are shown."
      />
      <PageBody>
        <Card>
          <CardHeader>
            <CardTitle>Lead scoring: baseline vs AI vs hybrid</CardTitle>
            <CardDescription>
              {dataset
                ? `${dataset.name} v${dataset.version} · ${dataset.item_count} labelled leads · SHA-256 ${dataset.checksum_sha256.slice(0, 12)}…`
                : 'Precision and recall carry 95% Wilson intervals.'}
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            {scoringRuns.isError ? (
              <ErrorState error={scoringRuns.error} />
            ) : scoringRuns.isPending ? (
              <LoadingRows rows={3} />
            ) : (
              <ComparisonTable latest={latest} />
            )}
            <p className="text-xs text-muted-foreground">
              Run it with <code className="font-mono">uv run python -m evaluation.run --dataset datasets/leads.json</code> in{' '}
              <code className="font-mono">backend/</code>. Methodology: <code className="font-mono">docs/EVALUATION.md</code>.
            </p>
          </CardContent>
        </Card>

        {runs.length === 0 && !scoringRuns.isPending ? (
          <EmptyState title="No scoring evaluation stored yet" description="Run the evaluation CLI to populate this page." />
        ) : (
          selected && (
            <>
              <div className="flex flex-wrap items-center gap-3">
                <span className="text-sm font-medium">Run details</span>
                <OptionSelect
                  aria-label="Evaluation run"
                  className="w-80"
                  value={selected.id}
                  onChange={(value) => setSelectedId(value)}
                  options={runs.map((run) => ({
                    value: run.id,
                    label: `${humanize(strategyOf(run))} · ${formatDateTime(run.started_at)}`,
                  }))}
                />
                <StatusBadge tone={selected.status === 'completed' ? 'success' : selected.status === 'failed' ? 'danger' : 'info'}>
                  {humanize(selected.status)}
                </StatusBadge>
              </div>
              <ScoringRunDetail key={selected.id} run={selected} />
            </>
          )
        )}

        <div className="grid gap-6 lg:grid-cols-2">
          <SuiteCard
            title="Outreach quality"
            description="Grounding, fact coverage and placeholders, plus an LLM-judge rubric"
            run={outreachRuns.data?.items[0]}
          />
          <SuiteCard
            title="Agent performance"
            description="Task completion, tool-call success, calls, time and cost per task"
            run={agentRuns.data?.items[0]}
          />
        </div>
      </PageBody>
    </>
  )
}
