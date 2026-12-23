import { expect, test } from 'bun:test'
import type { Grant, Group, Member } from '@/api/client'
import {
  accessOf,
  ALL_PEOPLE,
  losersOf,
  objectName,
  objectOf,
  receiverDetail,
  receiverName,
  receiverOf,
  receiverOptions,
  receiverToGive,
  type GrantObject,
} from './grants'

function person(user_id: string, over: Partial<Member> = {}): Member {
  return {
    user_id,
    email: `${user_id}@example.com`,
    service_account: null,
    display_name: null,
    picture: null,
    pending: false,
    role: 'member',
    ...over,
  }
}

function account(user_id: string, id: string, name: string): Member {
  const project = { id: 'p1', display_name: 'Sales' }
  return person(user_id, { email: null, service_account: { id, name, project } })
}

const members = [
  account('u1', 'a1', 'etl'),
  person('olivia', { role: 'owner' }),
  person('nina'),
  person('max', { display_name: 'Max' }),
  account('u2', 'a2', 'bi'),
]

const analysts: Group = {
  id: 'g1',
  display_name: 'Analysts',
  members: [members[2]],
  grants: 0,
  created_at: '',
}
const team = { kind: 'group', id: 'g1', display_name: 'Analysts' } as const

function grant(receiver: Grant['receiver'], object: GrantObject, access: Grant['access']): Grant {
  return { id: '1', receiver, object, access, state: 'applied', given_by: null, given_at: '' }
}

const prod = objectOf('prod', '', '', '')
const lab = objectOf('lab', '', '', '')

const max = {
  kind: 'person',
  user_id: 'max',
  email: 'max@example.com',
  display_name: 'Max',
} as const
const etl = { kind: 'service_account', id: 'a1', name: 'etl' } as const

test('access can be given to all people, groups, people, then service accounts, not to owners', () => {
  expect(receiverOptions(members, [analysts])).toEqual([
    { value: ALL_PEOPLE, label: 'All people' },
    { value: 'group:g1', label: 'Analysts (group)' },
    { value: 'max', label: 'Max (max@example.com)' },
    { value: 'nina', label: 'nina@example.com' },
    { value: 'u2', label: 'bi (service account)' },
    { value: 'u1', label: 'etl (service account)' },
  ])
})

test('losersOf names each receiver once', () => {
  const changes = [{ losing: [max, etl] }, { losing: [] }, { losing: [{ kind: 'all_people' }, max, team] }]
  expect(losersOf(changes as Parameters<typeof losersOf>[0])).toBe('Max, etl, all people and Analysts')
  expect(losersOf([{ losing: [] }])).toBe('')
})

test('receiverToGive leaves out what the API does not take', () => {
  expect(receiverToGive(max)).toEqual({ kind: 'person', user_id: 'max' })
  expect(receiverToGive(etl)).toEqual({ kind: 'service_account', id: 'a1' })
  expect(receiverToGive(team)).toEqual({ kind: 'group', id: 'g1' })
  expect(receiverToGive({ kind: 'all_people' })).toEqual({ kind: 'all_people' })
})

test('receiverOf names a service account by its own id', () => {
  expect(receiverOf(ALL_PEOPLE, members)).toEqual({ kind: 'all_people' })
  expect(receiverOf('group:g1', members)).toEqual({ kind: 'group', id: 'g1' })
  expect(receiverOf('nina', members)).toEqual({ kind: 'person', user_id: 'nina' })
  expect(receiverOf('u1', members)).toEqual({ kind: 'service_account', id: 'a1' })
})

test('objectOf names a catalog, a namespace, a table or a volume, in lowercase', () => {
  expect(lab).toEqual({ catalog: 'lab', namespace: null, table: null, volume: null })
  expect(objectOf('lab', 'Raw.Shop', '', '')).toEqual({
    catalog: 'lab',
    namespace: ['raw', 'shop'],
    table: null,
    volume: null,
  })
  const orders = objectOf('lab', 'raw', 'Orders', '')
  expect(orders).toEqual({ catalog: 'lab', namespace: ['raw'], table: 'orders', volume: null })
  expect(objectName(orders)).toBe('lab.raw.orders')
  expect(objectName(lab)).toBe('lab')
  const files = objectOf('lab', 'Raw', '', 'files')
  expect(files).toEqual({ catalog: 'lab', namespace: ['raw'], table: null, volume: 'files' })
  expect(objectName(files)).toBe('lab.raw.files')
  // The API leaves out nothing, but may.
  expect(objectName({ catalog: 'lab' })).toBe('lab')
})

test('accessOf finds the grant of that receiver on that catalog', () => {
  const grants = [
    grant({ kind: 'all_people' }, prod, 'read'),
    grant(etl, prod, 'write'),
    grant(max, lab, 'read'),
    grant(team, lab, 'write'),
  ]

  expect(accessOf(grants, receiverOf('group:g1', members), lab)).toBe('write')
  expect(accessOf(grants, receiverOf('group:g2', members), lab)).toBeNull()
  expect(accessOf(grants, receiverOf('u1', members), prod)).toBe('write')
  expect(accessOf(grants, receiverOf('u2', members), prod)).toBeNull()
  expect(accessOf(grants, receiverOf('max', members), lab)).toBe('read')
  // What all people have is another grant.
  expect(accessOf(grants, receiverOf('max', members), prod)).toBeNull()
  expect(accessOf(grants, { kind: 'all_people' }, prod)).toBe('read')
  expect(accessOf(grants, { kind: 'all_people' }, lab)).toBeNull()
})

test('accessOf tells a catalog, its namespaces, their tables and their volumes apart', () => {
  const receiver = receiverOf('u1', members)
  const grants = [
    grant(etl, objectOf('lab', 'raw', '', ''), 'write'),
    grant(etl, objectOf('lab', 'raw', 'shop', ''), 'read'),
  ]

  expect(accessOf(grants, receiver, lab)).toBeNull()
  expect(accessOf(grants, receiver, objectOf('lab', 'RAW', '', ''))).toBe('write')
  expect(accessOf(grants, receiver, objectOf('lab', 'raw', 'shop', ''))).toBe('read')
  // A volume or namespace in raw, not the table of that name.
  expect(accessOf(grants, receiver, objectOf('lab', 'raw', '', 'shop'))).toBeNull()
  expect(accessOf(grants, receiver, objectOf('lab', 'raw.shop', '', ''))).toBeNull()
})

test('a receiver is told by name, and by more where that is not enough', () => {
  expect([receiverName(max), receiverDetail(max)]).toEqual(['Max', 'max@example.com'])
  const invited = { ...max, display_name: null }
  expect([receiverName(invited), receiverDetail(invited)]).toEqual(['max@example.com', ''])
  expect([receiverName(etl), receiverDetail(etl)]).toEqual(['etl', 'Service account'])
})
