import { describe, expect, it } from 'vitest'

import { formatDate, formatDuration, formatPercent, formatRelative, formatUsd } from './format'

describe('format helpers', () => {
  it('treats date-only values as local calendar days', () => {
    const expected = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(2026, 11, 2))
    expect(formatDate('2026-12-02')).toBe(expected)
  })

  it('keeps "not defined" distinct from zero', () => {
    expect(formatPercent(null)).toBe('n/a')
    expect(formatPercent(0)).toBe('0%')
    expect(formatPercent(0.4589, 1)).toBe('45.9%')
  })

  it('shows sub-cent costs with enough precision', () => {
    expect(formatUsd('0.0016')).toBe('$0.0016')
    expect(formatUsd(0)).toBe('$0.00')
    expect(formatUsd(null)).toBe('—')
  })

  it('formats durations and relative times', () => {
    expect(formatDuration('2026-01-01T00:00:00Z', '2026-01-01T00:01:10Z')).toBe('1m 10s')
    const now = new Date('2026-01-01T12:00:00Z')
    expect(formatRelative('2026-01-01T12:00:30Z', now)).toBe('just now')
    expect(formatRelative('2026-01-01T09:00:00Z', now)).toMatch(/3 hours ago/)
  })
})
