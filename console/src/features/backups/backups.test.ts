import { describe, expect, test } from 'bun:test'
import type { BackupItem, Backups } from '@/api/client'
import {
  blockedBy,
  canBeChecked,
  defaultReads,
  keptCount,
  newestGood,
  pollInterval,
  retriesSchedule,
  warningsOf,
  worstTone,
} from './backups'

const NOW = '2026-12-25T10:00:00Z'
const OFF_SINCE = '2026-12-20T10:00:00Z'

let ids = 0
function item(status: BackupItem['status'], more: Partial<BackupItem> = {}): BackupItem {
  const ended = status === 'succeeded' || status === 'failed'
  return {
    id: String(++ids),
    kind: 'backup',
    reads: null,
    status,
    cause: 'schedule',
    asked_by: null,
    created_at: '2026-12-25T02:00:00Z',
    started_at: '2026-12-25T02:00:00Z',
    finished_at: ended ? '2026-12-25T02:06:00Z' : null,
    size: null,
    step: null,
    error: null,
    warning: null,
    tries: 1,
    last_try_at: null,
    removed: false,
    other_installation: false,
    ...more,
  }
}

function backups(more: Partial<Backups> = {}): Backups {
  return {
    state: 'fine',
    problem: null,
    reason: null,
    off_since: null,
    destination: { kind: 'folder', path: '/mnt/disk' },
    schedule: '0 2 * * *',
    timezone: 'UTC',
    keep_daily: 7,
    keep_weekly: 4,
    next_at: '2026-12-26T02:00:00Z',
    last_check: null,
    damage: null,
    service_seen_at: NOW,
    items: [item('succeeded')],
    ...more,
  }
}

const NOTHING_KNOWN = { destination: null, schedule: null, timezone: null, next_at: null }
const OFF = backups({ ...NOTHING_KNOWN, state: 'off', off_since: OFF_SINCE, items: [] })
const FAILED = backups({ state: 'failed', problem: 'failed', reason: 'No connection' })
const WRONG_SETTINGS = backups({ ...FAILED, ...NOTHING_KNOWN })
const NOT_RUNNING = backups({ state: 'not_running', problem: 'not_running', next_at: null })
const DAMAGE = { found_at: NOW, found: 'pack 12ab is missing' }
const check = (status: BackupItem['status']) => item(status, { kind: 'check', reads: 'all' })

describe('warningsOf', () => {
  test('none while backups are fine or wait for the first', () => {
    expect(warningsOf(backups(), null)).toEqual([])
    expect(warningsOf(backups({ state: 'waiting', items: [] }), null)).toEqual([])
  })

  test('failed, late and not running', () => {
    expect(warningsOf(FAILED, null)).toEqual(['failed'])
    expect(warningsOf(backups({ state: 'late', problem: 'late' }), null)).toEqual(['late'])
    expect(warningsOf(NOT_RUNNING, null)).toEqual(['not_running'])
  })

  test('what was wrong stays while a new try runs', () => {
    const running = [item('running'), item('failed')]
    expect(warningsOf({ ...FAILED, state: 'running', items: running }, null)).toEqual(['failed'])
  })

  test('wrong settings are not a backup that failed', () => {
    expect(warningsOf(WRONG_SETTINGS, null)).toEqual(['settings'])
    expect(warningsOf({ ...WRONG_SETTINGS, state: 'late', problem: 'late' }, null)).toEqual(['late'])
  })

  test('damage beside any other', () => {
    expect(warningsOf(backups({ damage: DAMAGE }), null)).toEqual(['damage'])
    expect(warningsOf({ ...FAILED, damage: DAMAGE }, null)).toEqual(['failed', 'damage'])
  })

  test('off, until it is dismissed', () => {
    expect(warningsOf(OFF, null)).toEqual(['off'])
    expect(warningsOf(OFF, OFF_SINCE)).toEqual([])
  })

  test('off is back when backups were on in between', () => {
    expect(warningsOf(backups(), OFF_SINCE)).toEqual([])
    expect(warningsOf({ ...OFF, off_since: '2026-12-24T10:00:00Z' }, OFF_SINCE)).toEqual(['off'])
  })

  test('nothing else can be dismissed', () => {
    for (const each of [FAILED, WRONG_SETTINGS, NOT_RUNNING, backups({ damage: DAMAGE })]) {
      expect(warningsOf(each, OFF_SINCE)).toHaveLength(1)
    }
    // Also a service that stopped while backups were off.
    expect(warningsOf({ ...NOT_RUNNING, off_since: OFF_SINCE }, OFF_SINCE)).toEqual(['not_running'])
  })
})

test('worstTone', () => {
  expect(worstTone([])).toBeNull()
  expect(worstTone(['off'])).toBe('warn')
  expect(worstTone(['not_running', 'damage'])).toBe('fail')
})

describe('blockedBy', () => {
  test('nothing after a backup, a failure or damage', () => {
    for (const each of [backups(), FAILED, backups({ damage: DAMAGE }), backups({ items: [] })]) {
      expect(blockedBy(each)).toBeNull()
    }
  })

  test('one that waits or runs, a check too', () => {
    expect(blockedBy(backups({ items: [item('queued'), item('succeeded')] }))).toBe('active')
    expect(blockedBy(backups({ items: [item('running')] }))).toBe('active')
    expect(blockedBy(backups({ items: [check('running')] }))).toBe('active')
  })

  test('a service that is not running, backups that are off, and wrong settings', () => {
    expect(blockedBy(NOT_RUNNING)).toBe('not_running')
    expect(blockedBy({ ...NOT_RUNNING, ...NOTHING_KNOWN, service_seen_at: null })).toBe('not_running')
    expect(blockedBy(OFF)).toBe('off')
    expect(blockedBy(WRONG_SETTINGS)).toBe('settings')
    expect(blockedBy({ ...WRONG_SETTINGS, state: 'late', problem: 'late' })).toBe('settings')
  })
})

describe('the backups that count', () => {
  const good = item('succeeded')
  const theirs = item('succeeded', { other_installation: true, cause: null })
  const items = [
    item('running'),
    check('succeeded'),
    item('failed'),
    theirs,
    item('succeeded', { removed: true }),
    good,
    item('succeeded'),
  ]

  test('this installation made them, and they are still there', () => {
    expect(newestGood(backups({ items }))).toBe(good)
    expect(keptCount(backups({ items }))).toBe(2)
  })

  test("after a restore, only the old server's are there: they can be checked", () => {
    const restored = backups({ state: 'waiting', items: [theirs] })
    expect(newestGood(restored)).toBeUndefined()
    expect(keptCount(restored)).toBe(0)
    expect(canBeChecked(restored)).toBe(true)
  })

  test('nothing to check without a backup', () => {
    const none = [item('failed'), item('succeeded', { removed: true }), check('failed')]
    expect(canBeChecked(backups({ items: none }))).toBe(false)
  })
})

describe('retriesSchedule', () => {
  const byHand = item('failed', { cause: 'person' })
  const theirs = item('failed', { other_installation: true })

  test('after a failure of the schedule, until one succeeds', () => {
    expect(retriesSchedule(backups({ items: [item('failed'), item('succeeded')] }))).toBe(true)
    expect(retriesSchedule(backups({ items: [byHand, item('failed')] }))).toBe(true)
    expect(retriesSchedule(backups({ items: [item('succeeded'), item('failed')] }))).toBe(false)
  })

  test("not after one by hand, or the old server's", () => {
    expect(retriesSchedule(backups({ items: [byHand, item('succeeded')] }))).toBe(false)
    expect(retriesSchedule(backups({ items: [theirs] }))).toBe(false)
  })
})

test('only a check of all data clears damage', () => {
  expect(defaultReads(backups())).toBe('structure')
  expect(defaultReads(backups({ damage: DAMAGE }))).toBe('all')
})

describe('pollInterval', () => {
  test('often while one waits or runs, and until the service has said how it went', () => {
    const ended = item('succeeded', { finished_at: '2026-12-25T09:59:50Z' })
    expect(pollInterval(backups({ items: [item('queued')] }))).toBe(2000)
    expect(pollInterval(backups({ items: [item('running')] }))).toBe(2000)
    expect(pollInterval(backups({ items: [ended] }))).toBe(2000)
    // A service that is gone says nothing more.
    expect(pollInterval({ ...NOT_RUNNING, items: [ended] })).toBe(30_000)
  })

  test('seldom otherwise', () => {
    expect(pollInterval(undefined)).toBe(30_000)
    expect(pollInterval(backups())).toBe(30_000)
  })
})
