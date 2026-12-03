import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'
import type { operations } from '@/lib/api/schema'
import type { ImportReport, LeadCreate, LeadStage, LeadUpdate, ScoringMethod } from '@/lib/api/types'

export type LeadListParams = NonNullable<operations['list_leads_api_v1_leads_get']['parameters']['query']>
type BulkBody = NonNullable<operations['bulk_update_leads_api_v1_leads_bulk_post']['requestBody']>['content']['application/json']

export const leadKeys = {
  all: ['leads'] as const,
  list: (params: LeadListParams) => [...leadKeys.all, 'list', params] as const,
  detail: (id: string) => [...leadKeys.all, 'detail', id] as const,
  scores: (id: string) => [...leadKeys.all, 'scores', id] as const,
}

// Lead changes ripple into the pipeline, dashboard and approval views.
const DEPENDENT_KEYS = [['leads'], ['pipeline'], ['dashboard']] as const

function useInvalidateLeads() {
  const queryClient = useQueryClient()
  return () => Promise.all(DEPENDENT_KEYS.map((queryKey) => queryClient.invalidateQueries({ queryKey })))
}

export function useLeads(params: LeadListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: leadKeys.list(params),
    queryFn: () => unwrap(api.GET('/api/v1/leads', { params: { query: params } })),
    placeholderData: keepPreviousData,
    enabled: options.enabled,
  })
}

export function useLead(id: string) {
  return useQuery({
    queryKey: leadKeys.detail(id),
    queryFn: () => unwrap(api.GET('/api/v1/leads/{lead_id}', { params: { path: { lead_id: id } } })),
    enabled: Boolean(id),
  })
}

export function useCreateLead() {
  const invalidate = useInvalidateLeads()
  return useMutation({
    mutationFn: (body: LeadCreate) => unwrap(api.POST('/api/v1/leads', { body })),
    onSuccess: invalidate,
  })
}

export function useUpdateLead(id: string) {
  const invalidate = useInvalidateLeads()
  return useMutation({
    mutationFn: (body: LeadUpdate) =>
      unwrap(api.PATCH('/api/v1/leads/{lead_id}', { params: { path: { lead_id: id } }, body })),
    onSuccess: invalidate,
  })
}

export function useDeleteLead() {
  const invalidate = useInvalidateLeads()
  return useMutation({
    mutationFn: (id: string) => unwrap(api.DELETE('/api/v1/leads/{lead_id}', { params: { path: { lead_id: id } } })),
    onSuccess: invalidate,
  })
}

export function useChangeStage() {
  const invalidate = useInvalidateLeads()
  return useMutation({
    mutationFn: ({ id, stage }: { id: string; stage: LeadStage }) =>
      unwrap(api.POST('/api/v1/leads/{lead_id}/stage', { params: { path: { lead_id: id } }, body: { stage } })),
    onSuccess: invalidate,
  })
}

export function useBulkLeads() {
  const invalidate = useInvalidateLeads()
  return useMutation({
    mutationFn: (body: BulkBody) => unwrap(api.POST('/api/v1/leads/bulk', { body })),
    onSuccess: invalidate,
  })
}

export function useImportLeads() {
  const invalidate = useInvalidateLeads()
  return useMutation({
    mutationFn: ({ file, dryRun }: { file: File; dryRun: boolean }): Promise<ImportReport> =>
      unwrap(
        api.POST('/api/v1/leads/import', {
          params: { query: { dry_run: dryRun } },
          // The generated type describes the multipart field as a string; the real payload
          // is the File, serialised by the browser as multipart/form-data.
          body: { file: '' },
          bodySerializer: () => {
            const form = new FormData()
            form.append('file', file)
            return form
          },
        }),
      ),
    onSuccess: (report) => {
      if (!report.dry_run && report.imported > 0) void invalidate()
    },
  })
}

export function useLeadScores(id: string) {
  return useQuery({
    queryKey: leadKeys.scores(id),
    queryFn: () =>
      unwrap(api.GET('/api/v1/leads/{lead_id}/scores', { params: { path: { lead_id: id }, query: { limit: 20 } } })),
  })
}

export function useScoreLead(id: string) {
  const invalidate = useInvalidateLeads()
  return useMutation({
    mutationFn: (method: ScoringMethod) =>
      unwrap(api.POST('/api/v1/leads/{lead_id}/score', { params: { path: { lead_id: id }, query: { method } } })),
    onSuccess: invalidate,
  })
}

export function useBulkScore() {
  const invalidate = useInvalidateLeads()
  return useMutation({
    mutationFn: (leadIds: string[]) =>
      unwrap(api.POST('/api/v1/scoring/bulk', { body: { method: 'rules', lead_ids: leadIds, only_unscored: false } })),
    onSuccess: invalidate,
  })
}
