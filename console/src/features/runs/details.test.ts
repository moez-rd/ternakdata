import { describe, expect, test } from 'bun:test'
import type { Run } from '@/api/client'
import { hasNotebookRuns, hiddenDetails, hiddenInList, notebookOf } from './details'

const loader = { id: '9a2342696cb8', name: 'loader', enabled: true }
const started_at = '2026-12-22T10:00:00Z'
const hidden = { details_visible: false, run_as: loader, started_at }

describe("a run's details", () => {
  test('are shown without a word to who may see them', () => {
    expect(hiddenDetails({ ...hidden, details_visible: true })).toBeUndefined()
    expect(hiddenDetails({ details_visible: true, run_as: null, started_at })).toBeUndefined()
  })

  test('are hidden naming the account the run recorded', () => {
    expect(hiddenDetails(hidden)).toBe(
      'Only people who may use service account loader can see the details.',
    )
  })

  test('are hidden before the run has an account of its own', () => {
    expect(hiddenDetails({ ...hidden, run_as: null, started_at: null })).toBe(
      'Only people who may use the service account of its target can see the details.',
    )
  })

  test('are for owners once the account is deleted', () => {
    expect(hiddenDetails({ ...hidden, run_as: null })).toStartWith('Only project owners')
  })

  test('are explained once for each account in a list', () => {
    const nightly = { ...hidden, run_as: { ...loader, name: 'nightly' } }

    expect(hiddenInList([hidden, nightly, hidden, { ...hidden, details_visible: true }])).toEqual([
      'Only people who may use service account loader can see the details.',
      'Only people who may use service account nightly can see the details.',
    ])
    expect(hiddenInList([])).toEqual([])
  })
})

describe('the notebook a run executed', () => {
  const run = (status: Run['status'], details_visible = true, main_file: string | null = 'a.ipynb') =>
    ({ status, details_visible, main_file, code_version: 1 as number | null, commit: null as string | null })

  test('is there once the run ended, also when it failed', () => {
    expect(notebookOf(run('succeeded'))).toBe('shown')
    expect(notebookOf(run('failed'))).toBe('shown')
    expect(notebookOf(run('running'))).toBeNull()
    expect(notebookOf(run('cancelled'))).toBeNull()
  })

  test('is hidden from who may not see the details', () => {
    expect(notebookOf(run('succeeded', false))).toBe('hidden')
    expect(notebookOf(run('running', false))).toBeNull()
  })

  test('is not there when the run failed before it had the code from Git', () => {
    const git = (commit: string | null) => ({
      ...run('failed'),
      code_version: null,
      commit,
    })
    expect(notebookOf(git(null))).toBeNull()
    expect(notebookOf(git('9f8e7d6'))).toBe('shown')
  })

  test('is not there for a Python file', () => {
    expect(notebookOf(run('succeeded', true, 'a.py'))).toBeNull()
    expect(hasNotebookRuns([run('succeeded', true, 'a.py'), run('queued', true, null)])).toBe(false)
    expect(hasNotebookRuns([run('succeeded', true, 'a.py'), run('succeeded')])).toBe(true)
  })
})
