import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/schema'

export const scoringKeys = { profiles: ['scoring', 'profiles'] as const }

export function useScoringProfiles() {
  return useQuery({
    queryKey: scoringKeys.profiles,
    queryFn: () => unwrap(api.GET('/api/v1/scoring/profiles')),
  })
}

export function useCreateProfile() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: components['schemas']['ScoringProfileCreate']) =>
      unwrap(api.POST('/api/v1/scoring/profiles', { body })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: scoringKeys.profiles }),
  })
}

export function useUpdateProfile() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & components['schemas']['ScoringProfileUpdate']) =>
      unwrap(api.PATCH('/api/v1/scoring/profiles/{profile_id}', { params: { path: { profile_id: id } }, body })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: scoringKeys.profiles }),
  })
}

export function useActivateProfile() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.POST('/api/v1/scoring/profiles/{profile_id}/activate', { params: { path: { profile_id: id } } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: scoringKeys.profiles }),
  })
}
