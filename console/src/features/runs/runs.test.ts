import { describe, expect, test } from 'bun:test'
import type { Run } from '@/api/client'
import { describeParameters, runMode } from './runs'

const DAY = { name: 'day', type: 'date', value: '2026-12-31' } as const
const FULL = { name: 'full', type: 'boolean', value: false } as const

function run(kind: Run['target']['kind'], parameters: Run['parameters']): Run {
  return { target: { kind, id: 'a', display_name: 'a' }, parameters, result: null } as Run
}

test('describeParameters reads what each kind of target is asked', () => {
  expect(describeParameters([DAY, FULL])).toBe('day=2026-12-31, full=false')
  expect(describeParameters({ parameters: { day: '2026-12-31' } })).toBe('day=2026-12-31')
  expect(describeParameters({ command: 'run', select: ['tag:daily'] })).toBe('dbt run --select tag:daily')
  expect(describeParameters({ tables: ['orders'], full_refresh: true })).toBe('orders · full refresh')
  expect(describeParameters([])).toBe('')
})

describe('runMode', () => {
  test('of a whole ingestion is all its tables', () => {
    expect(runMode(run('ingestion', { full_refresh: false }))).toBe('All tables')
  })

  test('of code without parameters is nothing', () => {
    expect(runMode(run('script', []))).toBe('-')
    expect(runMode(run('transformation', { parameters: {} }))).toBe('-')
  })
})
