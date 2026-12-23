import { expect, test } from 'bun:test'
import type { Grant, Member } from '@/api/client'
import {
  accessOf,
  ALL_PEOPLE,
  receiverDetail,
  receiverName,
  receiverOf,
  receiverOptions,
  receiverToGive,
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

function grant(receiver: Grant['receiver'], catalog: string, access: Grant['access']): Grant {
  return { id: '1', receiver, object: { catalog }, access, given_by: null, given_at: '' }
}

const max = {
  kind: 'person',
  user_id: 'max',
  email: 'max@example.com',
  display_name: 'Max',
} as const
const etl = { kind: 'service_account', id: 'a1', name: 'etl' } as const

test('access can be given to all people, then people, then service accounts, not to owners', () => {
  expect(receiverOptions(members)).toEqual([
    { value: ALL_PEOPLE, label: 'All people' },
    { value: 'max', label: 'Max (max@example.com)' },
    { value: 'nina', label: 'nina@example.com' },
    { value: 'u2', label: 'bi (service account)' },
    { value: 'u1', label: 'etl (service account)' },
  ])
})

test('receiverToGive leaves out what the API does not take', () => {
  expect(receiverToGive(max)).toEqual({ kind: 'person', user_id: 'max' })
  expect(receiverToGive(etl)).toEqual({ kind: 'service_account', id: 'a1' })
  expect(receiverToGive({ kind: 'all_people' })).toEqual({ kind: 'all_people' })
})

test('receiverOf names a service account by its own id', () => {
  expect(receiverOf(ALL_PEOPLE, members)).toEqual({ kind: 'all_people' })
  expect(receiverOf('nina', members)).toEqual({ kind: 'person', user_id: 'nina' })
  expect(receiverOf('u1', members)).toEqual({ kind: 'service_account', id: 'a1' })
})

test('accessOf finds the grant of that receiver on that catalog', () => {
  const grants = [
    grant({ kind: 'all_people' }, 'prod', 'read'),
    grant(etl, 'prod', 'write'),
    grant(max, 'lab', 'read'),
  ]

  expect(accessOf(grants, receiverOf('u1', members), 'prod')).toBe('write')
  expect(accessOf(grants, receiverOf('u2', members), 'prod')).toBeNull()
  expect(accessOf(grants, receiverOf('max', members), 'lab')).toBe('read')
  // What all people have is another grant.
  expect(accessOf(grants, receiverOf('max', members), 'prod')).toBeNull()
  expect(accessOf(grants, { kind: 'all_people' }, 'prod')).toBe('read')
  expect(accessOf(grants, { kind: 'all_people' }, 'lab')).toBeNull()
})

test('a receiver is told by name, and by more where that is not enough', () => {
  expect([receiverName(max), receiverDetail(max)]).toEqual(['Max', 'max@example.com'])
  const invited = { ...max, display_name: null }
  expect([receiverName(invited), receiverDetail(invited)]).toEqual(['max@example.com', ''])
  expect([receiverName(etl), receiverDetail(etl)]).toEqual(['etl', 'Service account'])
})
