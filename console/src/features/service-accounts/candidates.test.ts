import { expect, test } from 'bun:test'
import type { Member } from '@/api/client'
import { candidates, memberLabel } from './candidates'

function person(email: string, over: Partial<Member> = {}): Member {
  return {
    user_id: email,
    email,
    service_account: null,
    display_name: null,
    picture: null,
    pending: false,
    role: 'member',
    ...over,
  }
}

function account(id: string, name: string): Member {
  const project = { id: 'p1', display_name: 'Sales' }
  return person(id, { email: null, service_account: { id, name, project } })
}

const olivia = person('olivia@example.com', { role: 'owner' })
const max = person('max@example.com', { display_name: 'Max' })
const nina = person('nina@example.com')
const loader = account('a1', 'loader')
const bot = account('a2', 'ci-bot')

test('candidates leaves out who has use permission already', () => {
  const members = [olivia, max, nina, loader, bot]
  expect(candidates(members, [], 'a1')).toEqual([max, nina, bot])
  expect(candidates(members, [max, bot], 'a1')).toEqual([nina])
})

test('memberLabel tells members apart', () => {
  expect(memberLabel(max)).toBe('Max (max@example.com)')
  expect(memberLabel(nina)).toBe('nina@example.com')
  expect(memberLabel(bot)).toBe('ci-bot (service account)')
})
