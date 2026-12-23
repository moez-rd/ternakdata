import { describe, expect, test } from 'bun:test'
import { canPublish, publisherOf, type TargetAccess } from './permissions'

const access = (use_permission: boolean): TargetAccess => ({
  run_as: { id: 'eab352ca0517', name: 'loader', enabled: true },
  use_permission,
})

describe('canPublish', () => {
  test('a transformation needs use permission, whatever the role', () => {
    expect(canPublish('transformations', access(true), false)).toBe(true)
    expect(canPublish('transformations', access(false), false)).toBe(false)
  })

  test('so does the file of a job', () => {
    expect(canPublish('jobs', access(true), false)).toBe(true)
    expect(canPublish('jobs', access(false), true)).toBe(false)
  })

  test('a Python ingestion stays with owners', () => {
    expect(canPublish('ingestions', access(true), false)).toBe(false)
    expect(canPublish('ingestions', access(true), true)).toBe(true)
  })
})

test('publisherOf names who to ask', () => {
  expect(publisherOf('ingestions', access(false))).toBe('a project owner')
  expect(publisherOf('transformations', access(false))).toBe(
    'someone who may use service account loader',
  )
})
