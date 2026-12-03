import { Loader2 } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'

import { useCreateCompany, useUpdateCompany } from '@/api/companies'
import { Field } from '@/components/common/Field'
import { OptionSelect } from '@/components/common/OptionSelect'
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
import type { CompanyCreate, CompanyRead } from '@/lib/api/types'

type RevenueRange = NonNullable<CompanyCreate['revenue_range']>
const REVENUE_RANGES: RevenueRange[] = ['<$1M', '$1M-$10M', '$10M-$50M', '$50M-$100M', '$100M-$500M', '$500M-$1B', '>$1B']

interface FormState {
  name: string
  domain: string
  website: string
  industry: string
  country: string
  employee_count: string
  revenue_range: RevenueRange | undefined
  founded_year: string
  description: string
  products_services: string
  target_segments: string
  sales_notes: string
}

function initialState(company?: CompanyRead): FormState {
  return {
    name: company?.name ?? '',
    domain: company?.domain ?? '',
    website: company?.website ?? '',
    industry: company?.industry ?? '',
    country: company?.country ?? '',
    employee_count: company?.employee_count?.toString() ?? '',
    revenue_range: (company?.revenue_range as RevenueRange | null) ?? undefined,
    founded_year: company?.founded_year?.toString() ?? '',
    description: company?.description ?? '',
    products_services: company?.products_services.join(', ') ?? '',
    target_segments: company?.target_segments.join(', ') ?? '',
    sales_notes: company?.sales_notes ?? '',
  }
}

const orNull = (value: string) => (value.trim() === '' ? null : value.trim())
const toInt = (value: string) => (value.trim() === '' ? null : Number.parseInt(value, 10))
const toList = (value: string) =>
  value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)

/** Create a company or edit one (managers only; company records are shared by the team). */
export function CompanyFormDialog({ company, trigger }: { company?: CompanyRead; trigger: ReactNode }) {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState<FormState>(() => initialState(company))
  const create = useCreateCompany()
  const update = useUpdateCompany(company?.id ?? '')
  const mutation = company ? update : create

  function onOpenChange(next: boolean) {
    if (next) {
      setForm(initialState(company))
      mutation.reset()
    }
    setOpen(next)
  }

  function set<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((current) => ({ ...current, [key]: value }))
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const body = {
      name: form.name.trim(),
      domain: form.domain.trim(),
      industry: form.industry.trim(),
      website: orNull(form.website),
      country: orNull(form.country),
      employee_count: toInt(form.employee_count),
      revenue_range: form.revenue_range ?? null,
      founded_year: toInt(form.founded_year),
      description: orNull(form.description),
      products_services: toList(form.products_services),
      target_segments: toList(form.target_segments),
      sales_notes: orNull(form.sales_notes),
    }
    try {
      if (company) {
        await update.mutateAsync(body)
        toast.success('Company updated')
        setOpen(false)
      } else {
        const created = await create.mutateAsync(body)
        toast.success('Company created')
        setOpen(false)
        await navigate(`/companies/${created.id}`)
      }
    } catch {
      // Rendered inline from mutation.error.
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{company ? 'Edit company' : 'New company'}</DialogTitle>
          <DialogDescription>Only enter facts you can verify; AI features treat these fields as ground truth.</DialogDescription>
        </DialogHeader>
        <form id="company-form" onSubmit={handleSubmit} className="grid gap-4 sm:grid-cols-2">
          {mutation.isError && (
            <Alert variant="destructive" className="sm:col-span-2">
              <AlertDescription>{errorMessage(mutation.error)}</AlertDescription>
            </Alert>
          )}
          <Field label="Name" htmlFor="co-name">
            <Input id="co-name" required value={form.name} onChange={(e) => set('name', e.target.value)} />
          </Field>
          <Field label="Domain" htmlFor="co-domain" hint="e.g. acme.example">
            <Input id="co-domain" required value={form.domain} onChange={(e) => set('domain', e.target.value)} />
          </Field>
          <Field label="Industry" htmlFor="co-industry">
            <Input id="co-industry" required value={form.industry} onChange={(e) => set('industry', e.target.value)} />
          </Field>
          <Field label="Country" htmlFor="co-country">
            <Input id="co-country" value={form.country} onChange={(e) => set('country', e.target.value)} />
          </Field>
          <Field label="Employees" htmlFor="co-employees">
            <Input
              id="co-employees"
              type="number"
              min={1}
              value={form.employee_count}
              onChange={(e) => set('employee_count', e.target.value)}
            />
          </Field>
          <Field label="Revenue range" htmlFor="co-revenue">
            <OptionSelect
              id="co-revenue"
              value={form.revenue_range}
              onChange={(value) => set('revenue_range', value)}
              options={REVENUE_RANGES.map((value) => ({ value, label: value }))}
              allLabel="Unknown"
            />
          </Field>
          <Field label="Website" htmlFor="co-website">
            <Input id="co-website" placeholder="https://" value={form.website} onChange={(e) => set('website', e.target.value)} />
          </Field>
          <Field label="Founded" htmlFor="co-founded">
            <Input id="co-founded" type="number" value={form.founded_year} onChange={(e) => set('founded_year', e.target.value)} />
          </Field>
          <Field label="Description" htmlFor="co-description" className="sm:col-span-2">
            <Textarea id="co-description" rows={3} value={form.description} onChange={(e) => set('description', e.target.value)} />
          </Field>
          <Field label="Products and services" htmlFor="co-products" hint="Comma-separated" className="sm:col-span-2">
            <Input id="co-products" value={form.products_services} onChange={(e) => set('products_services', e.target.value)} />
          </Field>
          <Field label="Target segments" htmlFor="co-segments" hint="Comma-separated" className="sm:col-span-2">
            <Input id="co-segments" value={form.target_segments} onChange={(e) => set('target_segments', e.target.value)} />
          </Field>
          <Field label="Sales notes" htmlFor="co-notes" className="sm:col-span-2">
            <Textarea id="co-notes" rows={3} value={form.sales_notes} onChange={(e) => set('sales_notes', e.target.value)} />
          </Field>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="company-form"
            disabled={!form.name.trim() || !form.domain.trim() || !form.industry.trim() || mutation.isPending}
          >
            {mutation.isPending && <Loader2 className="animate-spin" aria-hidden />}
            {company ? 'Save changes' : 'Create company'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
