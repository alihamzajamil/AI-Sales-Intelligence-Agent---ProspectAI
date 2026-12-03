import { Check, Loader2, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { useDecideApproval } from '@/api/approvals'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { errorMessage } from '@/lib/api/client'
import type { Approval } from '@/lib/api/types'

/**
 * Approve (which executes the action) or reject a pending request. Only rendered when the
 * backend says this user may decide it; the backend re-checks on submit.
 */
export function DecisionControls({ approval, compact = false }: { approval: Approval; compact?: boolean }) {
  const decide = useDecideApproval()
  const [note, setNote] = useState('')

  if (approval.status !== 'pending_approval') return null
  if (!approval.can_decide) {
    return (
      <p className="text-xs text-muted-foreground">
        Awaiting a decision from a manager or the lead's owner.
      </p>
    )
  }

  async function submit(decision: 'approve' | 'reject') {
    try {
      const result = await decide.mutateAsync({ id: approval.id, decision, note: note.trim() || undefined })
      if (decision === 'reject') toast.success('Rejected. This action can no longer run.')
      else if (result.status === 'executed') toast.success('Approved and executed')
      else toast.error(`Approved, but execution failed: ${String(result.execution_result?.message ?? 'see details')}`)
      setNote('')
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  const pending = decide.isPending ? decide.variables.decision : null
  return (
    <div className="flex flex-col gap-2">
      {!compact && (
        <Textarea
          rows={2}
          placeholder="Decision note (optional)"
          aria-label="Decision note"
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      )}
      <div className="flex gap-2">
        <Button size="sm" disabled={decide.isPending} onClick={() => void submit('approve')}>
          {pending === 'approve' ? <Loader2 className="animate-spin" /> : <Check />} Approve
        </Button>
        <Button size="sm" variant="outline" disabled={decide.isPending} onClick={() => void submit('reject')}>
          {pending === 'reject' ? <Loader2 className="animate-spin" /> : <X />} Reject
        </Button>
      </div>
    </div>
  )
}
