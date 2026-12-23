import { describe, expect, test } from 'bun:test'
import type { Job } from '@/api/client'
import { hasVersions, jobActions } from './jobActions'

function job(code: 'workspace' | 'git' | null, use_permission = false, parameters: unknown[] = []) {
  const script = code && {
    code: { kind: code },
    run_as: { id: 'a1', name: 'reports', enabled: true },
    use_permission,
  }
  return { script, parameters: script ? parameters : {} } as unknown as Job
}
const DAYS = [{ name: 'days', type: 'integer', value: 7 }]

describe('jobActions', () => {
  test('a member only runs it', () => {
    expect(jobActions(job('workspace', false, DAYS), false)).toEqual({
      publish: false,
      runWithValues: false,
      manage: false,
    })
  })

  test('a member with use permission publishes, and runs with other values', () => {
    expect(jobActions(job('workspace', true, DAYS), false)).toEqual({
      publish: true,
      runWithValues: true,
      manage: false,
    })
  })

  test('an owner does all of it', () => {
    expect(jobActions(job('workspace', true, DAYS), true)).toEqual({
      publish: true,
      runWithValues: true,
      manage: true,
    })
  })

  test('code from Git is not published', () => {
    expect(jobActions(job('git', true, DAYS), true)).toMatchObject({
      publish: false,
      runWithValues: true,
    })
  })

  test('without parameters there are no other values', () => {
    expect(jobActions(job('workspace', true), true).runWithValues).toBe(false)
  })

  test('a job with an ingestion or a transformation is only managed', () => {
    expect(jobActions(job(null), true)).toEqual({
      publish: false,
      runWithValues: false,
      manage: true,
    })
  })
})

test('hasVersions is only for code from a workspace', () => {
  expect(hasVersions(job('workspace'))).toBe(true)
  expect(hasVersions(job('git'))).toBe(false)
  expect(hasVersions(job(null))).toBe(false)
})
