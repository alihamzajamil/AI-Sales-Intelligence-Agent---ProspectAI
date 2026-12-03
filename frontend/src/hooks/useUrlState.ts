import { useCallback } from 'react'
import { useSearchParams } from 'react-router'

type Allowed<T extends string> = readonly (T | { value: T })[]

function allowedValues<T extends string>(allowed: Allowed<T>): readonly string[] {
  return allowed.map((item) => (typeof item === 'string' ? item : item.value))
}

/**
 * List filters kept in the URL query string, so a filtered view survives reloads and can be
 * shared or bookmarked. Setting a value resets `page` unless the page itself is being set.
 */
export function useUrlState() {
  const [params, setParams] = useSearchParams()

  const get = useCallback((key: string) => params.get(key) ?? undefined, [params])
  /**
   * An enum-valued param, or undefined when it's missing or not one of `allowed`. A stale or
   * hand-edited link then falls back to the page default instead of sending a bad filter.
   */
  const oneOf = useCallback(
    <T extends string>(key: string, allowed: Allowed<T>): T | undefined => {
      const value = params.get(key)
      return value !== null && allowedValues(allowed).includes(value) ? (value as T) : undefined
    },
    [params],
  )
  const allOf = useCallback(
    <T extends string>(key: string, allowed: Allowed<T>): T[] => {
      const values = allowedValues(allowed)
      return params.getAll(key).filter((value) => values.includes(value)) as T[]
    },
    [params],
  )

  const set = useCallback(
    (updates: Record<string, string | string[] | number | boolean | undefined | null>) => {
      setParams(
        (current) => {
          const next = new URLSearchParams(current)
          for (const [key, value] of Object.entries(updates)) {
            next.delete(key)
            if (Array.isArray(value)) value.forEach((item) => next.append(key, item))
            else if (value !== undefined && value !== null && value !== '' && value !== false) {
              next.set(key, String(value))
            }
          }
          if (!('page' in updates)) next.delete('page')
          return next
        },
        { replace: true },
      )
    },
    [setParams],
  )

  const page = Math.max(1, Number(params.get('page')) || 1)
  return { get, oneOf, allOf, set, page }
}
