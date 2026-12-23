import type { Grant, Group } from '@/api/client'
import type { GrantObject } from './grants'
import { covers, grantsOf, objectText } from './missing'

/** What a service account can reach, by its own grants and those of its groups, as texts such as
 * "namespace lab.raw". Write also reads, so `reads` holds only what it cannot write. */
export function accessSummary(
  account: string,
  grants: readonly Grant[],
  groups: readonly Group[],
): { writes: string[]; reads: string[] } {
  const own = grantsOf(account, grants, groups)
  const writes = widest(own.filter(({ access }) => access === 'write').map(({ object }) => object))
  const reads = widest(own.map(({ object }) => object)).filter(
    (object) => !writes.some((written) => covers(written, object)),
  )
  return { writes: textsOf(writes), reads: textsOf(reads) }
}

/** The objects without those that another one holds, each once. */
function widest(objects: GrantObject[]): GrantObject[] {
  return objects.filter(
    (object, index) =>
      !objects.some(
        (other, at) => at !== index && covers(other, object) && (at < index || !covers(object, other)),
      ),
  )
}

const textsOf = (objects: GrantObject[]) => objects.map(objectText).sort()
