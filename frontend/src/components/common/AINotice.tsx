import { Sparkles } from 'lucide-react'

import { useAIStatus } from '@/api/overview'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'

/**
 * Explains why AI actions are disabled when no LLM provider is configured. The backend
 * returns a clear error in that case; this just says so before the user tries.
 */
export function AINotice({ feature }: { feature: string }) {
  const { data } = useAIStatus()
  if (!data || data.configured) return null
  return (
    <Alert>
      <Sparkles aria-hidden />
      <AlertTitle>AI provider not configured</AlertTitle>
      <AlertDescription>
        {feature} needs an LLM provider. Set <code className="font-mono text-xs">LLM_API_KEY</code> in the
        backend environment to enable it. Everything else keeps working.
      </AlertDescription>
    </Alert>
  )
}
