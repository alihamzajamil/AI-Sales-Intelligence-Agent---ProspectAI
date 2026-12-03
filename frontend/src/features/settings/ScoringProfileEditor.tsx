import { Loader2, Save } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { useActivateProfile, useCreateProfile, useScoringProfiles, useUpdateProfile } from '@/api/scoring'
import { useAuth } from '@/auth/context'
import { Field } from '@/components/common/Field'
import { OptionSelect } from '@/components/common/OptionSelect'
import { StatusBadge } from '@/components/common/StatusBadge'
import { ErrorState, LoadingRows } from '@/components/common/states'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { errorMessage } from '@/lib/api/client'
import type { CriterionWeights, ScoringConfig, ScoringProfile, Seniority } from '@/lib/api/types'
import { formatDateTime } from '@/lib/format'
import { SENIORITIES } from '@/lib/labels'

const WEIGHTS: { key: keyof CriterionWeights; label: string; source: 'Rules' | 'AI' }[] = [
  { key: 'industry_fit', label: 'Industry fit', source: 'Rules' },
  { key: 'company_size', label: 'Company size', source: 'Rules' },
  { key: 'title_relevance', label: 'Job title relevance', source: 'Rules' },
  { key: 'purchasing_power', label: 'Purchasing power', source: 'Rules' },
  { key: 'geography', label: 'Geography', source: 'Rules' },
  { key: 'business_need', label: 'Business need', source: 'AI' },
  { key: 'product_fit', label: 'Product fit', source: 'AI' },
]

// Lists are edited as comma-separated text and parsed on save.
interface FormState {
  name: string
  product_description: string
  target_industries: string
  adjacent_industries: string
  target_countries: string
  target_departments: string
  target_title_keywords: string
  target_seniorities: Seniority[]
  min_employees: string
  max_employees: string
  weights: Record<keyof CriterionWeights, string>
  high: string
  medium: string
}

function toForm(profile: ScoringProfile): FormState {
  const c = profile.config
  return {
    name: profile.name,
    product_description: profile.product_description,
    target_industries: c.target_industries.join(', '),
    adjacent_industries: (c.adjacent_industries ?? []).join(', '),
    target_countries: (c.target_countries ?? []).join(', '),
    target_departments: (c.target_departments ?? []).join(', '),
    target_title_keywords: (c.target_title_keywords ?? []).join(', '),
    target_seniorities: c.target_seniorities,
    min_employees: String(c.employee_range.min),
    max_employees: String(c.employee_range.max),
    weights: Object.fromEntries(WEIGHTS.map(({ key }) => [key, String(c.weights[key] ?? 0)])) as FormState['weights'],
    high: String(c.thresholds.high),
    medium: String(c.thresholds.medium),
  }
}

const list = (value: string) =>
  value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)

function toConfig(form: FormState): ScoringConfig {
  return {
    target_industries: list(form.target_industries),
    adjacent_industries: list(form.adjacent_industries),
    target_countries: list(form.target_countries),
    target_departments: list(form.target_departments),
    target_title_keywords: list(form.target_title_keywords),
    target_seniorities: form.target_seniorities,
    employee_range: { min: Number(form.min_employees), max: Number(form.max_employees) },
    weights: Object.fromEntries(WEIGHTS.map(({ key }) => [key, Number(form.weights[key]) || 0])) as CriterionWeights,
    thresholds: { high: Number(form.high), medium: Number(form.medium) },
  }
}

function ProfileForm({ profile, canEdit }: { profile: ScoringProfile; canEdit: boolean }) {
  const [form, setForm] = useState(() => toForm(profile))
  const [shown, setShown] = useState(`${profile.id}:${profile.version}`)
  if (shown !== `${profile.id}:${profile.version}`) {
    setShown(`${profile.id}:${profile.version}`)
    setForm(toForm(profile))
  }
  const update = useUpdateProfile()
  const create = useCreateProfile()
  const error = update.error ?? create.error

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((current) => ({ ...current, [key]: value }))
  const totalWeight = WEIGHTS.reduce((sum, { key }) => sum + (Number(form.weights[key]) || 0), 0)

  async function save() {
    try {
      const updated = await update.mutateAsync({
        id: profile.id,
        name: form.name.trim(),
        product_description: form.product_description.trim(),
        config: toConfig(form),
      })
      toast.success(`Saved as version ${updated.version}. New scores use it; earlier scores keep their snapshot.`)
    } catch {
      // Rendered below.
    }
  }

  async function saveAsNew() {
    try {
      const created = await create.mutateAsync({
        name: `${form.name.trim()} (copy)`,
        product_description: form.product_description.trim(),
        config: toConfig(form),
      })
      toast.success(`Created "${created.name}". Activate it to use it for scoring.`)
    } catch {
      // Rendered below.
    }
  }

  return (
    <div className="flex flex-col gap-6">
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{errorMessage(error)}</AlertDescription>
        </Alert>
      )}
      <fieldset disabled={!canEdit} className="grid gap-4 sm:grid-cols-2">
        <Field label="Profile name" htmlFor="sp-name">
          <Input id="sp-name" value={form.name} onChange={(e) => set('name', e.target.value)} />
        </Field>
        <div />
        <Field label="Product description" htmlFor="sp-product" hint="Used by the AI to judge product fit." className="sm:col-span-2">
          <Textarea id="sp-product" rows={3} value={form.product_description} onChange={(e) => set('product_description', e.target.value)} />
        </Field>
      </fieldset>

      <section className="flex flex-col gap-4">
        <h3 className="text-sm font-medium">Ideal customer profile</h3>
        <fieldset disabled={!canEdit} className="grid gap-4 sm:grid-cols-2">
          <Field label="Target industries" htmlFor="sp-ind" hint="Comma-separated; full credit">
            <Input id="sp-ind" value={form.target_industries} onChange={(e) => set('target_industries', e.target.value)} />
          </Field>
          <Field label="Adjacent industries" htmlFor="sp-adj" hint="Half credit">
            <Input id="sp-adj" value={form.adjacent_industries} onChange={(e) => set('adjacent_industries', e.target.value)} />
          </Field>
          <Field label="Minimum employees" htmlFor="sp-min">
            <Input id="sp-min" type="number" min={0} value={form.min_employees} onChange={(e) => set('min_employees', e.target.value)} />
          </Field>
          <Field label="Maximum employees" htmlFor="sp-max">
            <Input id="sp-max" type="number" min={0} value={form.max_employees} onChange={(e) => set('max_employees', e.target.value)} />
          </Field>
          <Field label="Target countries" htmlFor="sp-countries" hint="Leave empty for any country">
            <Input id="sp-countries" value={form.target_countries} onChange={(e) => set('target_countries', e.target.value)} />
          </Field>
          <Field label="Target departments" htmlFor="sp-dept">
            <Input id="sp-dept" value={form.target_departments} onChange={(e) => set('target_departments', e.target.value)} />
          </Field>
          <Field label="Title keywords" htmlFor="sp-titles" className="sm:col-span-2">
            <Input id="sp-titles" value={form.target_title_keywords} onChange={(e) => set('target_title_keywords', e.target.value)} />
          </Field>
          <div className="flex flex-col gap-2 sm:col-span-2">
            <Label>Target seniorities</Label>
            <div className="flex flex-wrap gap-x-5 gap-y-2">
              {SENIORITIES.filter((option) => option.value !== 'unknown').map((option) => (
                <label key={option.value} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={form.target_seniorities.includes(option.value)}
                    onCheckedChange={(checked) =>
                      set(
                        'target_seniorities',
                        checked
                          ? [...form.target_seniorities, option.value]
                          : form.target_seniorities.filter((value) => value !== option.value),
                      )
                    }
                  />
                  {option.label}
                </label>
              ))}
            </div>
          </div>
        </fieldset>
      </section>

      <section className="flex flex-col gap-3">
        <div>
          <h3 className="text-sm font-medium">Criteria weights</h3>
          <p className="text-xs text-muted-foreground">
            Scores are normalised over the criteria that could be evaluated, so weights are relative, not percentages.
          </p>
        </div>
        <fieldset disabled={!canEdit} className="overflow-hidden rounded-md border">
          <table className="w-full text-sm">
            <tbody>
              {WEIGHTS.map(({ key, label, source }) => {
                const weight = Number(form.weights[key]) || 0
                return (
                  <tr key={key} className="border-b last:border-0">
                    <td className="px-3 py-2">
                      <label htmlFor={`w-${key}`}>{label}</label>
                    </td>
                    <td className="px-3 py-2">
                      <StatusBadge tone={source === 'AI' ? 'accent' : 'neutral'}>{source}</StatusBadge>
                    </td>
                    <td className="w-24 px-3 py-2">
                      <Input
                        id={`w-${key}`}
                        type="number"
                        min={0}
                        max={100}
                        className="h-7"
                        value={form.weights[key]}
                        onChange={(e) => set('weights', { ...form.weights, [key]: e.target.value })}
                      />
                    </td>
                    <td className="w-20 px-3 py-2 text-right text-muted-foreground tabular-nums">
                      {totalWeight ? `${Math.round((weight / totalWeight) * 100)}%` : '—'}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </fieldset>
      </section>

      <section className="flex flex-col gap-3">
        <h3 className="text-sm font-medium">Qualification thresholds</h3>
        <fieldset disabled={!canEdit} className="grid max-w-md grid-cols-2 gap-4">
          <Field label="High from" htmlFor="sp-high">
            <Input id="sp-high" type="number" min={1} max={100} value={form.high} onChange={(e) => set('high', e.target.value)} />
          </Field>
          <Field label="Medium from" htmlFor="sp-medium">
            <Input id="sp-medium" type="number" min={0} max={99} value={form.medium} onChange={(e) => set('medium', e.target.value)} />
          </Field>
        </fieldset>
      </section>

      {canEdit ? (
        <div className="flex flex-wrap gap-2">
          <Button disabled={update.isPending} onClick={() => void save()}>
            {update.isPending ? <Loader2 className="animate-spin" /> : <Save />} Save changes
          </Button>
          <Button variant="outline" disabled={create.isPending} onClick={() => void saveAsNew()}>
            Save as new profile
          </Button>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">Only managers and admins can change scoring profiles.</p>
      )}
    </div>
  )
}

export function ScoringProfileEditor() {
  const { isManager } = useAuth()
  const profiles = useScoringProfiles()
  const activate = useActivateProfile()
  const [selectedId, setSelectedId] = useState<string | undefined>()

  if (profiles.isError) return <ErrorState error={profiles.error} onRetry={() => void profiles.refetch()} />
  if (profiles.isPending) return <LoadingRows rows={6} />
  const all = profiles.data
  const selected = all.find((profile) => profile.id === selectedId) ?? all.find((profile) => profile.is_active) ?? all[0]
  if (!selected) return <p className="text-sm text-muted-foreground">No scoring profile exists yet. Run the seed script.</p>

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          Scoring profile
          {selected.is_active && <StatusBadge tone="success">Active</StatusBadge>}
        </CardTitle>
        <CardDescription>
          Version {selected.version} · updated {formatDateTime(selected.updated_at)}. Every score stores the profile version it used.
        </CardDescription>
        <CardAction className="flex items-center gap-2">
          {all.length > 1 && (
            <OptionSelect
              aria-label="Scoring profile"
              className="w-56"
              value={selected.id}
              onChange={setSelectedId}
              options={all.map((profile) => ({ value: profile.id, label: `${profile.name}${profile.is_active ? ' (active)' : ''}` }))}
            />
          )}
          {isManager && !selected.is_active && (
            <Button
              size="sm"
              variant="outline"
              disabled={activate.isPending}
              onClick={() =>
                activate.mutate(selected.id, {
                  onSuccess: () => toast.success(`"${selected.name}" is now the active profile`),
                  onError: (error) => toast.error(errorMessage(error)),
                })
              }
            >
              Activate
            </Button>
          )}
        </CardAction>
      </CardHeader>
      <CardContent>
        <ProfileForm profile={selected} canEdit={isManager} />
      </CardContent>
    </Card>
  )
}
