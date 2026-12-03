import { useUsers } from '@/api/users'

import { OptionSelect } from './OptionSelect'

// The API uses `null` for "nobody"; the select needs a concrete value for that choice.
export const UNASSIGNED = 'unassigned'

/** Picks an active user; `allowUnassigned` adds a "nobody" choice that maps to `null`. */
export function UserSelect({
  id,
  value,
  onChange,
  allowUnassigned,
  disabled,
  'aria-label': ariaLabel,
}: {
  id?: string
  value: string | null
  onChange: (userId: string | null) => void
  allowUnassigned?: boolean
  disabled?: boolean
  'aria-label'?: string
}) {
  const { data: users = [] } = useUsers()
  const options = [
    ...(allowUnassigned ? [{ value: UNASSIGNED, label: 'Unassigned' }] : []),
    ...users.map((user) => ({ value: user.id, label: user.full_name })),
  ]
  return (
    <OptionSelect
      id={id}
      aria-label={ariaLabel}
      value={value ?? (allowUnassigned ? UNASSIGNED : undefined)}
      onChange={(next) => onChange(next === UNASSIGNED || next === undefined ? null : next)}
      options={options}
      placeholder="Select a person"
      disabled={disabled}
    />
  )
}
