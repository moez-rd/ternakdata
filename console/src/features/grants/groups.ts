import type { Group, Member } from '@/api/client'

/** The project's members who can join the group: not those in it, nor owners, who reach
 * everything without one. */
export function canJoin(members: readonly Member[], group: Group): Member[] {
  const inside = new Set(group.members.map((member) => member.user_id))
  return members.filter((member) => member.role !== 'owner' && !inside.has(member.user_id))
}

/** What deleting the group takes away. */
export function deletedWith({ grants, members }: Group): string {
  if (grants === 0) {
    return 'It has no grants.'
  }
  const lost =
    grants === 1 ? 'Its 1 grant is deleted with it.' : `Its ${grants} grants are deleted with it.`
  if (members.length === 0) {
    return lost
  }
  const whose = members.length === 1 ? 'Its 1 member loses' : `Its ${members.length} members lose`
  return `${lost} ${whose} at once what only the group gave them.`
}
