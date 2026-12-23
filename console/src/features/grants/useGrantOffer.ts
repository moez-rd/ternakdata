import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { grantsQuery, useGiveGrant } from '@/features/grants/api'
import type { GrantObject } from '@/features/grants/grants'
import { groupsQuery } from '@/features/grants/groupsApi'
import { offeredGrant, textOf } from '@/features/grants/missing'

/**
 * The grant that a target's form offers to give once the target is saved: write on
 * `destination` for `account`, the service account's id. For owners only: others may not see
 * the grants.
 */
export function useGrantOffer(project: string, account: string, destination: GrantObject | null) {
  const { data: grants } = useQuery(grantsQuery(project))
  const { data: groups } = useQuery(groupsQuery(project))
  const [on, setOn] = useState(true)
  const giving = useGiveGrant(project)
  const grant = offeredGrant(account, destination, grants, groups)

  return {
    /** What it gives, such as "write on namespace lab.raw"; null when nothing is missing. */
    text: grant && textOf(grant),
    on,
    setOn,
    /** Its line in the form's summary, if it is left on. */
    summary: grant && on ? [{ label: 'Gives it', text: textOf(grant) }] : [],
    /** Gives the grant, if it is offered and left on. When that fails the target stays saved,
     * and its page warns and offers the grant again. */
    async give() {
      if (grant && on) {
        await giving.mutateAsync(grant).catch(() => undefined)
      }
    },
  }
}

export type GrantOffer = ReturnType<typeof useGrantOffer>
