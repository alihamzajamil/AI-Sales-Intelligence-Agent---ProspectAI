import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/schema'

export const userKeys = { all: ['users'] as const }

export function useUsers(includeInactive = false) {
  return useQuery({
    queryKey: [...userKeys.all, { includeInactive }],
    queryFn: () => unwrap(api.GET('/api/v1/users', { params: { query: { include_inactive: includeInactive } } })),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  })
}

export function useCreateUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: components['schemas']['UserCreate']) => unwrap(api.POST('/api/v1/users', { body })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: userKeys.all }),
  })
}

export function useUpdateUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & components['schemas']['UserUpdate']) =>
      unwrap(api.PATCH('/api/v1/users/{user_id}', { params: { path: { user_id: id } }, body })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: userKeys.all }),
  })
}
