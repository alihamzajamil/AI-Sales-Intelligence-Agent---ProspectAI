import type { ReactNode } from 'react'

import type { Tone } from '@/lib/labels'
import { cn } from '@/lib/utils'

const TONE_CLASSES: Record<Tone, string> = {
  neutral: 'bg-muted text-muted-foreground ring-border',
  info: 'bg-sky-500/10 text-sky-700 ring-sky-600/20 dark:text-sky-300',
  accent: 'bg-violet-500/10 text-violet-700 ring-violet-600/20 dark:text-violet-300',
  success: 'bg-emerald-500/10 text-emerald-700 ring-emerald-600/20 dark:text-emerald-300',
  warning: 'bg-amber-500/10 text-amber-800 ring-amber-600/25 dark:text-amber-300',
  danger: 'bg-rose-500/10 text-rose-700 ring-rose-600/20 dark:text-rose-300',
}

export function StatusBadge({
  tone,
  children,
  className,
}: {
  tone: Tone
  children: ReactNode
  className?: string
}) {
  return (
    <span
      className={cn(
        'inline-flex h-5 shrink-0 items-center gap-1 rounded-md px-1.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset',
        TONE_CLASSES[tone],
        className,
      )}
    >
      {children}
    </span>
  )
}
