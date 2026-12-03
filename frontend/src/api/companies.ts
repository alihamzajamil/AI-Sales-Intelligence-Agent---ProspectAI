import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'
import type { components, operations } from '@/lib/api/schema'

export type CompanyListParams = NonNullable<operations['list_companies_api_v1_companies_get']['parameters']['query']>

export const companyKeys = {
  all: ['companies'] as const,
  list: (params: CompanyListParams) => [...companyKeys.all, 'list', params] as const,
  detail: (id: string) => [...companyKeys.all, 'detail', id] as const,
  facets: () => [...companyKeys.all, 'facets'] as const,
  semantic: (q: string) => [...companyKeys.all, 'semantic', q] as const,
}

export function useCompanies(params: CompanyListParams) {
  return useQuery({
    queryKey: companyKeys.list(params),
    queryFn: () => unwrap(api.GET('/api/v1/companies', { params: { query: params } })),
    placeholderData: keepPreviousData,
  })
}

export function useCompanySearch(q: string) {
  return useQuery({
    queryKey: companyKeys.semantic(q),
    queryFn: () => unwrap(api.GET('/api/v1/companies/semantic-search', { params: { query: { q, limit: 20 } } })),
    enabled: q.trim().length > 0,
  })
}

export function useCompany(id: string) {
  return useQuery({
    queryKey: companyKeys.detail(id),
    queryFn: () => unwrap(api.GET('/api/v1/companies/{company_id}', { params: { path: { company_id: id } } })),
  })
}

/** Industries and countries present in the data, for filter dropdowns. */
export function useCompanyFacets() {
  return useQuery({
    queryKey: companyKeys.facets(),
    queryFn: () => unwrap(api.GET('/api/v1/companies/facets')),
    staleTime: 10 * 60_000,
  })
}

export function useCreateCompany() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: components['schemas']['CompanyCreate']) => unwrap(api.POST('/api/v1/companies', { body })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: companyKeys.all }),
  })
}

export function useUpdateCompany(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: components['schemas']['CompanyUpdate']) =>
      unwrap(api.PATCH('/api/v1/companies/{company_id}', { params: { path: { company_id: id } }, body })),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: companyKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['leads'] }),
      ]),
  })
}
