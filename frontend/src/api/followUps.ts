import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'
import type { components, operations } from '@/lib/api/schema'

export type FollowUpListParams = NonNullable<operations['list_follow_ups_api_v1_follow_ups_get']['parameters']['query']>

export const followUpKeys = {
  all: ['follow-ups'] as const,
  list: (params: FollowUpListParams) => [...followUpKeys.all, 'list', params] as const,
}

function useInvalidateFollowUps() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: followUpKeys.all }),
      queryClient.invalidateQueries({ queryKey: ['dashboard'] }),
    ])
}

export function useFollowUps(params: FollowUpListParams) {
  return useQuery({
    queryKey: followUpKeys.list(params),
    queryFn: () => unwrap(api.GET('/api/v1/follow-ups', { params: { query: params } })),
    placeholderData: keepPreviousData,
  })
}

export function useCreateFollowUp() {
  const invalidate = useInvalidateFollowUps()
  return useMutation({
    mutationFn: (body: components['schemas']['FollowUpCreate']) => unwrap(api.POST('/api/v1/follow-ups', { body })),
    onSuccess: invalidate,
  })
}

export function useUpdateFollowUp() {
  const invalidate = useInvalidateFollowUps()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & components['schemas']['FollowUpUpdate']) =>
      unwrap(api.PATCH('/api/v1/follow-ups/{task_id}', { params: { path: { task_id: id } }, body })),
    onSuccess: invalidate,
  })
}

export function useDeleteFollowUp() {
  const invalidate = useInvalidateFollowUps()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE('/api/v1/follow-ups/{task_id}', { params: { path: { task_id: id } } })),
    onSuccess: invalidate,
  })
}
