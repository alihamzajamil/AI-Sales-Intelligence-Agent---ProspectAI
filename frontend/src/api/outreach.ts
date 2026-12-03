import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'
import type { components, operations } from '@/lib/api/schema'

export type DraftListParams = NonNullable<operations['list_drafts_api_v1_outreach_drafts_get']['parameters']['query']>

export const draftKeys = {
  all: ['drafts'] as const,
  list: (params: DraftListParams) => [...draftKeys.all, 'list', params] as const,
  detail: (id: string) => [...draftKeys.all, 'detail', id] as const,
}

function useInvalidateDrafts() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: draftKeys.all }),
      queryClient.invalidateQueries({ queryKey: ['dashboard'] }),
    ])
}

export function useDrafts(params: DraftListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: draftKeys.list(params),
    queryFn: () => unwrap(api.GET('/api/v1/outreach/drafts', { params: { query: params } })),
    placeholderData: keepPreviousData,
    enabled: options.enabled,
  })
}

export function useDraft(id: string | undefined) {
  return useQuery({
    queryKey: draftKeys.detail(id ?? ''),
    queryFn: () =>
      unwrap(api.GET('/api/v1/outreach/drafts/{draft_id}', { params: { path: { draft_id: id ?? '' } } })),
    enabled: Boolean(id),
  })
}

export function useGenerateDraft() {
  const invalidate = useInvalidateDrafts()
  return useMutation({
    mutationFn: (body: components['schemas']['GenerateDraftRequest']) =>
      unwrap(api.POST('/api/v1/outreach/drafts', { body })),
    onSuccess: invalidate,
  })
}

export function useRegenerateDraft() {
  const invalidate = useInvalidateDrafts()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & components['schemas']['RegenerateDraftRequest']) =>
      unwrap(api.POST('/api/v1/outreach/drafts/{draft_id}/regenerate', { params: { path: { draft_id: id } }, body })),
    onSuccess: invalidate,
  })
}

export function useUpdateDraft() {
  const invalidate = useInvalidateDrafts()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & components['schemas']['UpdateDraftRequest']) =>
      unwrap(api.PATCH('/api/v1/outreach/drafts/{draft_id}', { params: { path: { draft_id: id } }, body })),
    onSuccess: invalidate,
  })
}

export function useApproveDraft() {
  const invalidate = useInvalidateDrafts()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.POST('/api/v1/outreach/drafts/{draft_id}/approve', { params: { path: { draft_id: id } } })),
    onSuccess: invalidate,
  })
}

export function useDeleteDraft() {
  const invalidate = useInvalidateDrafts()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE('/api/v1/outreach/drafts/{draft_id}', { params: { path: { draft_id: id } } })),
    onSuccess: invalidate,
  })
}
