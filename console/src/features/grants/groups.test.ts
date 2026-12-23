import { expect, test } from 'bun:test'
import type { Group, Member } from '@/api/client'
import { canJoin, deletedWith } from './groups'

function member(user_id: string, role: Member['role'] = 'member'): Member {
  return {
    user_id,
    email: `${user_id}@example.com`,
    service_account: null,
    display_name: null,
    picture: null,
    pending: false,
    role,
  }
}

function group(grants: number, ...members: Member[]): Group {
  return { id: 'g1', display_name: 'Analysts', members, grants, created_at: '' }
}

const max = member('max')
const nina = member('nina')

test('whoever is not in the group can join it, except owners', () => {
  expect(canJoin([max, member('olivia', 'owner'), nina], group(0, max))).toEqual([nina])
})

test('deletedWith says how many grants go, and who loses by it', () => {
  expect(deletedWith(group(0, max))).toBe('It has no grants.')
  expect(deletedWith(group(1))).toBe('Its 1 grant is deleted with it.')
  expect(deletedWith(group(1, max))).toBe(
    'Its 1 grant is deleted with it. Its 1 member loses at once what only the group gave them.',
  )
  expect(deletedWith(group(3, max, nina))).toBe(
    'Its 3 grants are deleted with it. Its 2 members lose at once what only the group gave them.',
  )
})
