import { QueryClient } from '@tanstack/react-query'
import { describe, expect, test } from 'bun:test'
import type { Run } from '@/api/client'
import {
  projectRunsKey,
  recordCanceledRun,
  recordStartedRun,
  replaceRun,
  runKey,
  targetRunsKey,
} from './runCache'

function makeRun(id: string, status: Run['status']): Run {
  return {
    id,
    status,
  } as unknown as Run
}

describe('runCache', () => {
  test('builds consistent target run keys for ingestions and transformations', () => {
    expect(targetRunsKey({ project: 'demo', family: 'ingestions', slug: 'orders' })).toEqual([
      'projects',
      'demo',
      'ingestions',
      'orders',
      'runs',
    ])
    expect(targetRunsKey({ project: 'demo', family: 'transformations', slug: 'marts' })).toEqual([
      'projects',
      'demo',
      'transformations',
      'marts',
      'runs',
    ])
  })

  test('replaceRun replaces only the matching run id', () => {
    const r1 = makeRun('r1', 'running')
    const r2 = makeRun('r2', 'succeeded')
    const r1Canceled = makeRun('r1', 'cancelled')

    expect(replaceRun(undefined, r1Canceled)).toBeUndefined()
    expect(replaceRun([r1, r2], r1Canceled)).toEqual([r1Canceled, r2])
  })

  test('recordStartedRun prepends run, seeds detail cache, and invalidates project runs', () => {
    const queryClient = new QueryClient()
    const listKey = targetRunsKey({ project: 'demo', family: 'ingestions', slug: 'py-ingest' })
    const oldRun = makeRun('r1', 'succeeded')
    const newRun = makeRun('r2', 'queued')

    queryClient.setQueryData(projectRunsKey('demo'), [oldRun])
    recordStartedRun(queryClient, 'demo', listKey, newRun)

    expect(queryClient.getQueryData(listKey)).toEqual([newRun])
    expect(queryClient.getQueryData(runKey('demo', 'r2'))).toEqual(newRun)
    expect(queryClient.getQueryState(projectRunsKey('demo'))?.isInvalidated).toBe(true)

    const nextRun = makeRun('r3', 'queued')
    recordStartedRun(queryClient, 'demo', listKey, nextRun)
    expect(queryClient.getQueryData(listKey)).toEqual([nextRun, newRun])
  })

  test('recordCanceledRun updates list and detail cache and invalidates project runs', () => {
    const queryClient = new QueryClient()
    const listKey = targetRunsKey({ project: 'demo', family: 'transformations', slug: 'marts' })
    const r1 = makeRun('r1', 'running')
    const r2 = makeRun('r2', 'succeeded')
    const r1Canceled = makeRun('r1', 'cancelled')

    queryClient.setQueryData(listKey, [r1, r2])
    queryClient.setQueryData(runKey('demo', 'r1'), r1)
    queryClient.setQueryData(projectRunsKey('demo'), [r1, r2])

    recordCanceledRun(queryClient, 'demo', listKey, r1Canceled)

    expect(queryClient.getQueryData(listKey)).toEqual([r1Canceled, r2])
    expect(queryClient.getQueryData(runKey('demo', 'r1'))).toEqual(r1Canceled)
    expect(queryClient.getQueryState(projectRunsKey('demo'))?.isInvalidated).toBe(true)
  })
})
