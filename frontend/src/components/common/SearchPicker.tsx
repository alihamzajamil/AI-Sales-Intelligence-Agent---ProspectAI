import { Check, ChevronsUpDown, Loader2 } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'
import { cn } from '@/lib/utils'

export interface PickerOption {
  id: string
  label: string
  description?: string
}

/**
 * A searchable single-select over a server-side list (companies, leads), for lists too
 * large to load into a plain dropdown.
 */
export function SearchPicker({
  id,
  value,
  onChange,
  useOptions,
  placeholder,
  searchPlaceholder,
  disabled,
}: {
  id?: string
  value: PickerOption | null
  onChange: (option: PickerOption) => void
  useOptions: (query: string) => { options: PickerOption[]; isLoading: boolean }
  placeholder: string
  searchPlaceholder: string
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const debounced = useDebouncedValue(query)
  const { options, isLoading } = useOptions(debounced)

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          type="button"
          variant="outline"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          className="w-full justify-between font-normal"
        >
          <span className={cn('truncate', !value && 'text-muted-foreground')}>{value?.label ?? placeholder}</span>
          <ChevronsUpDown className="opacity-50" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-(--radix-popover-trigger-width) min-w-72 p-2" align="start">
        <Input
          autoFocus
          placeholder={searchPlaceholder}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          aria-label={searchPlaceholder}
        />
        <ul className="mt-2 max-h-64 overflow-y-auto" role="listbox">
          {isLoading && (
            <li className="flex items-center gap-2 px-2 py-2 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" aria-hidden /> Searching…
            </li>
          )}
          {!isLoading && options.length === 0 && (
            <li className="px-2 py-2 text-sm text-muted-foreground">No matches.</li>
          )}
          {options.map((option) => (
            <li key={option.id} role="option" aria-selected={value?.id === option.id}>
              <button
                type="button"
                className="flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted"
                onClick={() => {
                  onChange(option)
                  setOpen(false)
                }}
              >
                <Check className={cn('mt-0.5 size-4 shrink-0', value?.id === option.id ? 'opacity-100' : 'opacity-0')} />
                <span className="min-w-0">
                  <span className="block truncate">{option.label}</span>
                  {option.description && (
                    <span className="block truncate text-xs text-muted-foreground">{option.description}</span>
                  )}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}
