import type { AccessChange, Grant, GrantGive, Group, Member } from '@/api/client'
import type { IconName } from '@/components/Icon'
import type { SelectOption } from '@/components/ui/Select'
import { memberLabel } from '../service-accounts/candidates'

export type Access = Grant['access']
export type GrantObject = Grant['object']

export const ACCESS_LABELS: Record<Access, string> = {
  read: 'Read',
  write: 'Write',
}

export const RECEIVER_ICONS: Record<Grant['receiver']['kind'], IconName> = {
  all_people: 'members',
  person: 'person',
  service_account: 'service-accounts',
  group: 'members',
}

/** The value of the built-in group in the receiver select. Another group has its id after
 * `GROUP`; people and service accounts have their user id. */
export const ALL_PEOPLE = 'all_people'
const GROUP = 'group:'

export function receiverName(receiver: Grant['receiver']): string {
  switch (receiver.kind) {
    case 'all_people':
      return 'All people'
    case 'person':
      return receiver.display_name ?? receiver.email
    case 'service_account':
      return receiver.name
    case 'group':
      return receiver.display_name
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
    case 'group':
      return 'Group'
  }
}

/** Who loses access by these changes, each once, as in "all people, Max and etl". */
export function losersOf(changes: readonly AccessChange[]): string {
  const names = changes.flatMap(({ losing }) =>
    losing.map((receiver) =>
      receiver.kind === 'all_people' ? 'all people' : receiverName(receiver),
    ),
  )
  return new Intl.ListFormat('en-GB').format(new Set(names))
}

/** Whom access can be given to: all people, then the project's groups, its people and its
 * service accounts by name. Not its owners, who need no grant. */
export function receiverOptions(
  members: readonly Member[],
  groups: readonly Group[],
): SelectOption[] {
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
    ...groups.map((group) => ({
      value: GROUP + group.id,
      label: `${group.display_name} (group)`,
    })),
    ...others.map(({ value, label }) => ({ value, label })),
  ]
}

/** The receiver a value of `receiverOptions` stands for, as the API takes it. */
export function receiverOf(value: string, members: readonly Member[]): GrantGive['receiver'] {
  if (value === ALL_PEOPLE) {
    return { kind: 'all_people' }
  }
  if (value.startsWith(GROUP)) {
    return { kind: 'group', id: value.slice(GROUP.length) }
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
    case 'group':
      return { kind: receiver.kind, id: receiver.id }
  }
}

/** The object the form's texts name: without a table or volume a namespace, without that the
 * catalog. The form takes a table or a volume, not both.
 * Dots separate a namespace's levels. In lowercase, as grants keep names: the catalog server
 * compares them without case. */
export function objectOf(
  catalog: string,
  namespace: string,
  table: string,
  volume: string,
): GrantObject {
  if (namespace === '') {
    return { catalog, namespace: null, table: null, volume: null }
  }
  return {
    catalog,
    namespace: namespace.toLowerCase().split('.'),
    table: table.toLowerCase() || null,
    volume: volume || null,
  }
}

/** The object's name in SQL, such as lab.raw.orders. */
export function objectName({ catalog, namespace, table, volume }: GrantObject): string {
  const inside = table ?? volume
  return [catalog, ...(namespace ?? []), ...(inside ? [inside] : [])].join('.')
}

export function objectIcon({ namespace, table, volume }: GrantObject): IconName {
  if (table) {
    return 'table'
  }
  if (volume) {
    return 'volume'
  }
  return namespace ? 'folder' : 'database'
}

/** The access the receiver has on the object by a grant of its own; null without one. */
export function accessOf(
  grants: readonly Grant[],
  receiver: GrantGive['receiver'],
  object: GrantObject,
): Access | null {
  const given = grants.find(
    (grant) => isSameObject(grant.object, object) && isSame(grant.receiver, receiver),
  )
  return given?.access ?? null
}

/** Not by name alone: lab.a.b is a table or a volume in a, or a namespace in it. */
function isSameObject(a: GrantObject, b: GrantObject): boolean {
  return (
    objectName(a) === objectName(b) &&
    Boolean(a.table) === Boolean(b.table) &&
    Boolean(a.volume) === Boolean(b.volume)
  )
}

function isSame(a: Grant['receiver'], b: GrantGive['receiver']): boolean {
  if (a.kind === 'person') {
    return b.kind === 'person' && a.user_id === b.user_id
  }
  if (a.kind === 'service_account') {
    return b.kind === 'service_account' && a.id === b.id
  }
  if (a.kind === 'group') {
    return b.kind === 'group' && a.id === b.id
  }
  return a.kind === b.kind
}
