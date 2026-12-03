import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'
import type { AgentRun, AgentRunStatus } from '@/lib/api/types'

const ACTIVE: AgentRunStatus[] = ['queued', 'running']
const POLL_MS = 2_000

export function isRunActive(run: Pick<AgentRun, 'status'> | undefined): boolean {
  return run !== undefined && ACTIVE.includes(run.status)
}

export const agentKeys = {
  all: ['agent-runs'] as const,
  list: (page: number, mine: boolean) => [...agentKeys.all, 'list', { page, mine }] as const,
  detail: (id: string) => [...agentKeys.all, 'detail', id] as const,
  trace: (id: string) => [...agentKeys.all, 'trace', id] as const,
}

export function useAgentRuns(page: number, mine: boolean) {
  return useQuery({
    queryKey: agentKeys.list(page, mine),
    queryFn: () => unwrap(api.GET('/api/v1/agent/runs', { params: { query: { page, page_size: 15, mine } } })),
    placeholderData: keepPreviousData,
    // Keep the list's status column live while any listed run is still working.
    refetchInterval: (query) => (query.state.data?.items.some(isRunActive) ? POLL_MS * 2 : false),
  })
}

export function useAgentRun(id: string | undefined) {
  return useQuery({
    queryKey: agentKeys.detail(id ?? ''),
    queryFn: () => unwrap(api.GET('/api/v1/agent/runs/{run_id}', { params: { path: { run_id: id ?? '' } } })),
    enabled: Boolean(id),
    refetchInterval: (query) => (isRunActive(query.state.data) ? POLL_MS : false),
  })
}

export function useAgentTrace(id: string | undefined, active: boolean) {
  return useQuery({
    queryKey: agentKeys.trace(id ?? ''),
    // A run has at most a few hundred steps (bounded by its tool and LLM call limits), so
    // re-reading the trace is cheap and avoids merging pages client-side.
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/agent/runs/{run_id}/trace', {
          params: { path: { run_id: id ?? '' }, query: { after_seq: 0, limit: 500 } },
        }),
      ),
    enabled: Boolean(id),
    refetchInterval: active ? POLL_MS : false,
  })
}

export function useStartRun() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (objective: string) => unwrap(api.POST('/api/v1/agent/runs', { body: { objective } })),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: agentKeys.all }),
        queryClient.invalidateQueries({ queryKey: ['dashboard'] }),
      ]),
  })
}

export function useCancelRun() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.POST('/api/v1/agent/runs/{run_id}/cancel', { params: { path: { run_id: id } } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: agentKeys.all }),
  })
}
