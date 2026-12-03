import { useAIStatus } from '@/api/overview'

/** True when AI-backed actions can run; `undefined` while the status is loading. */
export function useAIConfigured(): boolean | undefined {
  return useAIStatus().data?.configured
}
