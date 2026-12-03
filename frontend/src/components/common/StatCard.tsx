import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'

export function StatCard({
  label,
  value,
  hint,
  to,
}: {
  label: string
  value: ReactNode
  hint?: ReactNode
  to?: string
}) {
  const body = (
    <Card className={cn('gap-1 px-4 py-4', to && 'transition-colors hover:bg-muted/50')}>
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <p className="text-2xl font-semibold tracking-tight tabular-nums">{value}</p>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </Card>
  )
  return to ? (
    <Link to={to} className="rounded-xl focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none">
      {body}
    </Link>
  ) : (
    body
  )
}
