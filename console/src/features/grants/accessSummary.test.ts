import { expect, test } from 'bun:test'
import type { Grant, Group } from '@/api/client'
import { accessSummary } from './accessSummary'
import { objectOf, type Access, type GrantObject } from './grants'

const lab = objectOf('lab', '', '', '')
const raw = objectOf('lab', 'raw', '', '')
const orders = objectOf('lab', 'raw', 'orders', '')
const mart = objectOf('mart', 'sales', '', '')

const etl = { kind: 'service_account', id: 'a1', name: 'etl' } as const
const pipelines = { kind: 'group', id: 'g1', display_name: 'Pipelines' } as const
const inPipelines = [{ id: 'g1', members: [{ service_account: { id: 'a1' } }] }] as Group[]

function grant(receiver: Grant['receiver'], object: GrantObject, access: Access): Grant {
  return { id: '1', receiver, object, access, state: 'applied', given_by: null, given_at: '' }
}

test('an account without grants reaches nothing', () => {
  const others = [
    grant({ ...etl, id: 'a2' }, lab, 'write'),
    grant({ kind: 'all_people' }, lab, 'read'),
    grant(pipelines, lab, 'read'),
  ]
  expect(accessSummary('a1', others, [])).toEqual({ writes: [], reads: [] })
})

test('its own grants and those of its groups count', () => {
  const grants = [grant(etl, mart, 'write'), grant(pipelines, lab, 'read')]
  expect(accessSummary('a1', grants, inPipelines)).toEqual({
    writes: ['namespace mart.sales'],
    reads: ['catalog lab'],
  })
})

test('what a wider grant gives is not said again', () => {
  const grants = [
    grant(etl, orders, 'read'),
    grant(etl, raw, 'read'),
    grant(pipelines, raw, 'read'),
  ]
  expect(accessSummary('a1', grants, inPipelines)).toEqual({
    writes: [],
    reads: ['namespace lab.raw'],
  })
  expect(accessSummary('a1', [...grants, grant(etl, raw, 'write')], inPipelines)).toEqual({
    writes: ['namespace lab.raw'],
    reads: [],
  })
})

test('a wider read stays beside a write inside it', () => {
  const grants = [grant(etl, lab, 'read'), grant(etl, raw, 'write')]
  expect(accessSummary('a1', grants, [])).toEqual({
    writes: ['namespace lab.raw'],
    reads: ['catalog lab'],
  })
})
