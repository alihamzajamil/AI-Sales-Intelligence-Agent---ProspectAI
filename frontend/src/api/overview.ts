import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'

export function useDashboardSummary() {
  return useQuery({
    queryKey: ['dashboard', 'summary'],
    queryFn: () => unwrap(api.GET('/api/v1/dashboard/summary')),
    refetchInterval: 30_000,
  })
}

export function usePipelineSummary(mine = false) {
  return useQuery({
    queryKey: ['pipeline', 'summary', { mine }],
    queryFn: () => unwrap(api.GET('/api/v1/pipeline/summary', { params: { query: { mine } } })),
  })
}

/** Whether an LLM provider is configured; AI actions are disabled with an explanation if not. */
export function useAIStatus() {
  return useQuery({
    queryKey: ['ai', 'status'],
    queryFn: () => unwrap(api.GET('/api/v1/ai/status')),
    staleTime: 5 * 60_000,
  })
}

export function useRefreshEmbeddings() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (onlyMissing: boolean) =>
      unwrap(api.POST('/api/v1/ai/embeddings/companies', { params: { query: { only_missing: onlyMissing } } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['ai', 'status'] }),
  })
}
