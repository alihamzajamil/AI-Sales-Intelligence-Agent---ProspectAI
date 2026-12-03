import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'
import type { operations } from '@/lib/api/schema'

export type ApprovalListParams = NonNullable<operations['list_approvals_api_v1_approvals_get']['parameters']['query']>

export const approvalKeys = {
  all: ['approvals'] as const,
  list: (params: ApprovalListParams) => [...approvalKeys.all, 'list', params] as const,
  detail: (id: string) => [...approvalKeys.all, 'detail', id] as const,
}

export function useApprovals(params: ApprovalListParams, options: { enabled?: boolean; refetchInterval?: number } = {}) {
  return useQuery({
    queryKey: approvalKeys.list(params),
    queryFn: () => unwrap(api.GET('/api/v1/approvals', { params: { query: params } })),
    placeholderData: keepPreviousData,
    ...options,
  })
}

export function useApproval(id: string | undefined) {
  return useQuery({
    queryKey: approvalKeys.detail(id ?? ''),
    queryFn: () => unwrap(api.GET('/api/v1/approvals/{request_id}', { params: { path: { request_id: id ?? '' } } })),
    enabled: Boolean(id),
  })
}

/** Approving executes the action, so nearly every view may change afterwards. */
function useInvalidateAfterDecision() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries()
}

export function useDecideApproval() {
  const invalidate = useInvalidateAfterDecision()
  return useMutation({
    mutationFn: ({ id, decision, note }: { id: string; decision: 'approve' | 'reject'; note?: string }) => {
      const options = { params: { path: { request_id: id } }, body: { note: note || null } }
      return unwrap(
        decision === 'approve'
          ? api.POST('/api/v1/approvals/{request_id}/approve', options)
          : api.POST('/api/v1/approvals/{request_id}/reject', options),
      )
    },
    onSuccess: invalidate,
  })
}

export function useProposeBulkQualify() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { min_score: number; limit: number }) =>
      unwrap(api.POST('/api/v1/approvals/proposals/bulk-qualify', { body })),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: approvalKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['dashboard'] }),
      ]),
  })
}
