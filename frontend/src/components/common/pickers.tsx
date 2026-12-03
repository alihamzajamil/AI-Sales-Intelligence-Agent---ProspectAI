import { useCompanies } from '@/api/companies'
import { useLeads } from '@/api/leads'
import { fullName } from '@/lib/format'

import { SearchPicker, type PickerOption } from './SearchPicker'

function useCompanyOptions(query: string) {
  const { data, isLoading } = useCompanies({ q: query || undefined, page_size: 10, sort: 'name' })
  return {
    isLoading,
    options: (data?.items ?? []).map((company) => ({
      id: company.id,
      label: company.name,
      description: [company.industry, company.country].filter(Boolean).join(' · '),
    })),
  }
}

function useLeadOptions(query: string) {
  const { data, isLoading } = useLeads({ q: query || undefined, page_size: 10, sort: '-updated_at' })
  return {
    isLoading,
    options: (data?.items ?? []).map((lead) => ({
      id: lead.id,
      label: fullName(lead),
      description: `${lead.job_title} · ${lead.company.name}`,
    })),
  }
}

type PickerProps = {
  id?: string
  value: PickerOption | null
  onChange: (option: PickerOption) => void
  disabled?: boolean
}

export function CompanyPicker(props: PickerProps) {
  return (
    <SearchPicker
      {...props}
      useOptions={useCompanyOptions}
      placeholder="Select a company"
      searchPlaceholder="Search companies"
    />
  )
}

export function LeadPicker(props: PickerProps) {
  return (
    <SearchPicker {...props} useOptions={useLeadOptions} placeholder="Select a lead" searchPlaceholder="Search leads" />
  )
}
