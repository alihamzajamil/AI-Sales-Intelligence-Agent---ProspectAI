import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'
import type { EvaluationSuite } from '@/lib/api/types'

export function useEvaluationRuns(suite: EvaluationSuite | undefined) {
  return useQuery({
    queryKey: ['evaluations', 'runs', { suite }],
    queryFn: () => unwrap(api.GET('/api/v1/evaluations/runs', { params: { query: { suite, page_size: 50 } } })),
    placeholderData: keepPreviousData,
  })
}

export function useEvaluationResults(runId: string | undefined, failedOnly: boolean, page: number) {
  return useQuery({
    queryKey: ['evaluations', 'results', runId, { failedOnly, page }],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/evaluations/runs/{run_id}/results', {
          params: { path: { run_id: runId ?? '' }, query: { failed_only: failedOnly, page, page_size: 25 } },
        }),
      ),
    enabled: Boolean(runId),
    placeholderData: keepPreviousData,
  })
}
