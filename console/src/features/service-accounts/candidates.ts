import type { Member } from '@/api/client'

/** A member by name, with the email that tells two of the same name apart. */
export function memberLabel(member: Member): string {
  if (member.service_account) {
    return `${member.service_account.name} (service account)`
  }
  return member.display_name
    ? `${member.display_name} (${member.email})`
    : (member.email ?? member.user_id)
}

/** The members who can be given use permission on service account `account`: not owners nor the
 * account itself, who have it, nor those given it before. */
export function candidates(
  members: readonly Member[],
  users: readonly Member[],
  account: string,
): Member[] {
  const given = new Set(users.map((user) => user.user_id))
  return members.filter(
    (member) =>
      member.role !== 'owner' &&
      member.service_account?.id !== account &&
      !given.has(member.user_id),
  )
}
