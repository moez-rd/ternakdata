import { expect, test } from 'bun:test'
import type { Grant, Group, MissingGrant } from '@/api/client'
import { objectOf, type Access, type GrantObject } from './grants'
import { missingLines, objectText, offeredGrant, reaches } from './missing'

const lab = objectOf('lab', '', '', '')
const raw = objectOf('lab', 'raw', '', '')
const orders = objectOf('lab', 'raw', 'orders', '')
const files = objectOf('lab', 'raw', '', 'files')

const etl = { kind: 'service_account', id: 'a1', name: 'etl' } as const
const pipelines = { kind: 'group', id: 'g1', display_name: 'Pipelines' } as const

function grant(receiver: Grant['receiver'], object: GrantObject, access: Access): Grant {
  return { id: '1', receiver, object, access, state: 'applied', given_by: null, given_at: '' }
}

/** Group Pipelines with these service accounts in it, by id. */
function group(...accounts: string[]): Group {
  return {
    id: 'g1',
    display_name: 'Pipelines',
    members: accounts.map((id) => ({
      user_id: `user-${id}`,
      email: null,
      service_account: { id, name: id, project: { id: 'p1', display_name: 'Sales' } },
      display_name: null,
      picture: null,
      pending: false,
      role: 'member',
    })),
    grants: 1,
    created_at: '',
  }
}

const give = (object: GrantObject) => ({
  receiver: { kind: 'service_account', id: 'a1' },
  access: 'write',
  object,
})

test('a form offers write on the destination that the account cannot write', () => {
  expect(offeredGrant('a1', raw, [], [])).toEqual(give(raw) as never)
  expect(offeredGrant('a1', raw, [grant(etl, raw, 'read')], [])).toEqual(give(raw) as never)
  expect(offeredGrant('a1', files, [grant(etl, orders, 'write')], [])).toEqual(
    give(files) as never,
  )
})

test('a form offers nothing when the account can write there', () => {
  expect(offeredGrant('a1', raw, [grant(etl, raw, 'write')], [])).toBeNull()
  expect(offeredGrant('a1', raw, [grant(etl, lab, 'write')], [])).toBeNull()
  expect(offeredGrant('a1', files, [grant(etl, raw, 'write')], [])).toBeNull()
  expect(offeredGrant('a1', files, [grant(etl, files, 'write')], [])).toBeNull()
})

test('a form offers nothing before all is known', () => {
  expect(offeredGrant('', raw, [], [])).toBeNull()
  expect(offeredGrant('a1', null, [], [])).toBeNull()
  expect(offeredGrant('a1', raw, undefined, [])).toBeNull()
  expect(offeredGrant('a1', raw, [], undefined)).toBeNull()
})

test('a grant to a group reaches the accounts in it only', () => {
  const grants = [grant(pipelines, raw, 'write')]

  expect(reaches('a1', 'write', raw, grants, [group('a1')])).toBe(true)
  expect(reaches('a1', 'write', raw, grants, [group('a2')])).toBe(false)
  expect(reaches('a1', 'read', raw, [grant({ kind: 'all_people' }, lab, 'read')], [])).toBe(false)
})

test('a grant reaches what it is on and what that holds', () => {
  const has = (on: GrantObject, object: GrantObject) =>
    reaches('a1', 'read', object, [grant(etl, on, 'read')], [])

  expect(has(lab, orders)).toBe(true)
  expect(has(raw, objectOf('lab', 'raw.daily', '', ''))).toBe(true)
  expect(has(raw, lab)).toBe(false)
  expect(has(raw, objectOf('lab', 'raw2', '', ''))).toBe(false)
  expect(has(raw, objectOf('prod', 'raw', '', ''))).toBe(false)
  expect(has(orders, raw)).toBe(false)
  // Table and volume of one name.
  expect(has(orders, objectOf('lab', 'raw', '', 'orders'))).toBe(false)
  // A volume's namespace comes as it is written.
  expect(has({ ...files, namespace: ['Raw'] }, files)).toBe(true)
})

test('the warning names each grant, and only owners can give it there', () => {
  const missing: MissingGrant[] = [
    { access: 'write', object: raw, message: '' },
    { access: 'read', object: files, message: '' },
  ]

  expect(missingLines(missing, false)).toEqual([
    { text: 'write on namespace lab.raw', give: null },
    { text: 'read on volume lab.raw.files', give: null },
  ])
  expect(missingLines(missing, true).map((line) => line.give)).toEqual(missing)
  expect(missingLines([], true)).toEqual([])
  expect(missingLines([missing[0], missing[0]], true)).toHaveLength(1)
})

test('objects are named with their kind', () => {
  expect([lab, raw, orders, files].map(objectText)).toEqual([
    'catalog lab',
    'namespace lab.raw',
    'table lab.raw.orders',
    'volume lab.raw.files',
  ])
})
