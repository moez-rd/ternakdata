import type { Grant, GrantGive, Group, MissingGrant } from '@/api/client'
import { objectName, type Access, type GrantObject } from './grants'

/** The object by kind and name, such as "namespace lab.raw". */
export function objectText(object: GrantObject): string {
  const { namespace, table, volume } = object
  const kind = volume ? 'volume' : table ? 'table' : namespace ? 'namespace' : 'catalog'
  return `${kind} ${objectName(object)}`
}

/** What a grant gives, such as "write on namespace lab.raw". */
export function textOf({ access, object }: Pick<MissingGrant, 'access' | 'object'>): string {
  return `${access} on ${objectText(object)}`
}

/** Whether a grant on `given` reaches all of `object`: the same one, or what holds it. */
export function covers(given: GrantObject, object: GrantObject): boolean {
  if (given.catalog !== object.catalog) {
    return false
  }
  const holder = levels(given)
  const place = levels(object)
  if (!holder.every((level, index) => level === place[index])) {
    return false
  }
  if (given.table || given.volume) {
    return (
      holder.length === place.length &&
      (given.table ?? null) === (object.table ?? null) &&
      (given.volume ?? null) === (object.volume ?? null)
    )
  }
  return true
}

/** In lowercase: a volume's namespace is given as it is written. */
function levels({ namespace }: GrantObject): string[] {
  return (namespace ?? []).map((level) => level.toLowerCase())
}

/** The grants of service account `account`, an id: to it, or to one of its groups. "All people"
 * holds no service accounts. */
export function grantsOf(
  account: string,
  grants: readonly Grant[],
  groups: readonly Group[],
): Grant[] {
  const inGroups = new Set(
    groups
      .filter((group) => group.members.some((member) => member.service_account?.id === account))
      .map((group) => group.id),
  )
  return grants.filter(({ receiver }) =>
    receiver.kind === 'service_account'
      ? receiver.id === account
      : receiver.kind === 'group' && inGroups.has(receiver.id),
  )
}

/** Whether service account `account`, an id, has the access to all of the object. */
export function reaches(
  account: string,
  access: Access,
  object: GrantObject,
  grants: readonly Grant[],
  groups: readonly Group[],
): boolean {
  return grantsOf(account, grants, groups).some(
    ({ object: given, access: has }) =>
      (has === 'write' || access === 'read') && covers(given, object),
  )
}

/** The grant a target's form offers: write on where it writes, when the account it runs as
 * lacks it. None before both are picked, or while the grants and groups are not known. */
export function offeredGrant(
  account: string,
  destination: GrantObject | null,
  grants: readonly Grant[] | undefined,
  groups: readonly Group[] | undefined,
): GrantGive | null {
  if (account === '' || !destination || !grants || !groups) {
    return null
  }
  return reaches(account, 'write', destination, grants, groups)
    ? null
    : grantFor(account, { access: 'write', object: destination })
}

/** What to send to give the service account a grant it lacks. */
export function grantFor(
  account: string,
  { access, object }: Pick<MissingGrant, 'access' | 'object'>,
): GrantGive {
  return { receiver: { kind: 'service_account', id: account }, access, object }
}

/** A line of the warning on a target or query endpoint: what is missing, and for owners the
 * grant their button gives. */
export interface MissingLine {
  text: string
  give: MissingGrant | null
}

/** One line for each grant: two tables may need the same one, on their catalog. */
export function missingLines(missing: readonly MissingGrant[], isOwner: boolean): MissingLine[] {
  const lines = new Map(missing.map((grant) => [textOf(grant), grant]))
  return [...lines].map(([text, grant]) => ({ text, give: isOwner ? grant : null }))
}
