import type { Grant, GrantGive, Member } from '@/api/client'
import type { IconName } from '@/components/Icon'
import type { SelectOption } from '@/components/ui/Select'
import { memberLabel } from '../service-accounts/candidates'

export type Access = Grant['access']

export const ACCESS_LABELS: Record<Access, string> = {
  read: 'Read',
  write: 'Write',
}

export const RECEIVER_ICONS: Record<Grant['receiver']['kind'], IconName> = {
  all_people: 'members',
  person: 'person',
  service_account: 'service-accounts',
}

/** The value of the built-in group in the receiver select; the others have their user id. */
export const ALL_PEOPLE = 'all_people'

export function receiverName(receiver: Grant['receiver']): string {
  switch (receiver.kind) {
    case 'all_people':
      return 'All people'
    case 'person':
      return receiver.display_name ?? receiver.email
    case 'service_account':
      return receiver.name
  }
}

/** What tells receivers of the same name apart; empty when the name says it. */
export function receiverDetail(receiver: Grant['receiver']): string {
  switch (receiver.kind) {
    case 'all_people':
      return ''
    case 'person':
      return receiver.display_name ? receiver.email : ''
    case 'service_account':
      return 'Service account'
  }
}

/** Whom access can be given to: all people, then the project's people and its service accounts
 * by name. Not its owners, who need no grant. */
export function receiverOptions(members: readonly Member[]): SelectOption[] {
  const others = members
    .filter((member) => member.role !== 'owner')
    .map((member) => ({
      value: member.user_id,
      label: memberLabel(member),
      isAccount: member.service_account !== null,
    }))
    .sort(
      (a, b) =>
        Number(a.isAccount) - Number(b.isAccount) || a.label.localeCompare(b.label),
    )
  return [
    { value: ALL_PEOPLE, label: 'All people' },
    ...others.map(({ value, label }) => ({ value, label })),
  ]
}

/** The receiver a value of `receiverOptions` stands for, as the API takes it. */
export function receiverOf(value: string, members: readonly Member[]): GrantGive['receiver'] {
  if (value === ALL_PEOPLE) {
    return { kind: 'all_people' }
  }
  const account = members.find((member) => member.user_id === value)?.service_account
  return account
    ? { kind: 'service_account', id: account.id }
    : { kind: 'person', user_id: value }
}

/** The receiver of a grant as the API takes it: it refuses the name and email it gives. */
export function receiverToGive(receiver: Grant['receiver']): GrantGive['receiver'] {
  switch (receiver.kind) {
    case 'all_people':
      return { kind: receiver.kind }
    case 'person':
      return { kind: receiver.kind, user_id: receiver.user_id }
    case 'service_account':
      return { kind: receiver.kind, id: receiver.id }
  }
}

/** The access the receiver has on the catalog by a grant of its own; null without one. */
export function accessOf(
  grants: readonly Grant[],
  receiver: GrantGive['receiver'],
  catalog: string,
): Access | null {
  const given = grants.find(
    (grant) => grant.object.catalog === catalog && isSame(grant.receiver, receiver),
  )
  return given?.access ?? null
}

function isSame(a: Grant['receiver'], b: GrantGive['receiver']): boolean {
  if (a.kind === 'person') {
    return b.kind === 'person' && a.user_id === b.user_id
  }
  if (a.kind === 'service_account') {
    return b.kind === 'service_account' && a.id === b.id
  }
  return a.kind === b.kind
}
