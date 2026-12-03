import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { cn } from '@/lib/utils'

// Radix Select reserves the empty string, so "no filter" needs a sentinel value.
const ALL = '__all__'

interface Option {
  value: string
  label: string
}

/**
 * A select over a fixed option list. With `allLabel`, it also offers an "all" choice that
 * maps to `undefined`, which is how list filters express "no filter".
 */
export function OptionSelect<T extends string>({
  value,
  onChange,
  options,
  allLabel,
  placeholder,
  id,
  className,
  disabled,
  'aria-label': ariaLabel,
}: {
  value: T | undefined
  onChange: (value: T | undefined) => void
  options: Option[]
  allLabel?: string
  placeholder?: string
  id?: string
  className?: string
  disabled?: boolean
  'aria-label'?: string
}) {
  return (
    <Select
      value={value ?? (allLabel ? ALL : '')}
      onValueChange={(next) => onChange(next === ALL ? undefined : (next as T))}
      disabled={disabled}
    >
      <SelectTrigger id={id} className={cn('w-full', className)} aria-label={ariaLabel}>
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {allLabel && <SelectItem value={ALL}>{allLabel}</SelectItem>}
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
