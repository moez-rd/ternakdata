import { expect, test } from 'bun:test'
import { formatDuration } from './format'

test('formatDuration', () => {
  const after = (seconds: number) =>
    formatDuration('2026-12-25T00:00:00Z', new Date(Date.UTC(2026, 11, 25, 0, 0, seconds)).toISOString())
  expect(after(45)).toBe('45 s')
  expect(after(185)).toBe('3 min 5 s')
  expect(after(3599)).toBe('59 min 59 s')
  expect(after(3600)).toBe('1 h 0 min')
  expect(after(6732)).toBe('1 h 52 min')
})
