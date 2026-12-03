import { CheckCircle2, CircleAlert } from 'lucide-react'

import { StatusBadge } from '@/components/common/StatusBadge'
import type { Draft } from '@/lib/api/types'

// Mirrors the backend's GroundingReport (app/services/outreach/grounding.py).
interface FactCheck {
  fact: string
  source: string
  supported: boolean
  used_in_body: boolean
  note?: string | null
}

interface Report {
  grounded: boolean
  personalized: boolean
  fact_checks: FactCheck[]
  unverified_figures: string[]
  placeholders: string[]
  word_count: number
  warnings: string[]
}

function Check({ ok, label }: { ok: boolean; label: string }) {
  const Icon = ok ? CheckCircle2 : CircleAlert
  return (
    <span className="flex items-center gap-1.5 text-sm">
      <Icon className={ok ? 'size-4 text-emerald-600' : 'size-4 text-amber-600'} aria-hidden />
      {label}
    </span>
  )
}

/** Which lead-specific facts the email uses, and whether each one checks out against the CRM. */
export function PersonalizationReport({ draft }: { draft: Draft }) {
  const report = draft.grounding_report as Report | null
  return (
    <div className="flex flex-col gap-4">
      {report && (
        <div className="flex flex-wrap gap-x-5 gap-y-1.5">
          <Check ok={report.grounded} label={report.grounded ? 'All facts verified' : 'Unverified content'} />
          <Check ok={report.personalized} label={report.personalized ? 'Personalised' : 'Generic (name/company only)'} />
          <span className="text-sm text-muted-foreground">{report.word_count} words</span>
        </div>
      )}
      <div>
        <p className="mb-2 text-xs font-medium text-muted-foreground">Facts used for personalisation</p>
        {draft.personalization_facts.length === 0 ? (
          <p className="text-sm text-muted-foreground">The model cited no lead-specific facts.</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {draft.personalization_facts.map((fact, index) => {
              const check = report?.fact_checks.find((item) => item.fact === fact.fact)
              return (
                <li key={index} className="rounded-md border p-2.5 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{fact.fact}</span>
                    {check && (
                      <StatusBadge tone={check.supported ? 'success' : 'warning'}>
                        {check.supported ? 'Verified' : 'Not found in source'}
                      </StatusBadge>
                    )}
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Source: <code className="font-mono">{fact.source}</code> · {fact.how_used}
                  </p>
                  {check?.note && <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">{check.note}</p>}
                </li>
              )
            })}
          </ul>
        )}
      </div>
      {report && (report.unverified_figures.length > 0 || report.placeholders.length > 0 || report.warnings.length > 0) && (
        <ul className="list-disc space-y-1 pl-5 text-sm text-amber-800 dark:text-amber-300">
          {report.unverified_figures.map((figure) => (
            <li key={`fig-${figure}`}>Figure not found in the lead, company or playbook data: “{figure}”</li>
          ))}
          {report.placeholders.map((placeholder) => (
            <li key={`ph-${placeholder}`}>Unfilled placeholder: {placeholder}</li>
          ))}
          {report.warnings.map((warning) => (
            <li key={`w-${warning}`}>{warning}</li>
          ))}
        </ul>
      )}
      {draft.rationale && (
        <div>
          <p className="mb-1 text-xs font-medium text-muted-foreground">Why this angle</p>
          <p className="text-sm text-muted-foreground">{draft.rationale}</p>
        </div>
      )}
    </div>
  )
}
