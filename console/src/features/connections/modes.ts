import type { Capability } from '@/api/client'

/** How an item's rows land in its table, as every connector's `mode` takes it. */
export type Mode = 'replace' | 'append' | 'merge'

const OPTIONS: { value: Mode; label: string }[] = [
  { value: 'replace', label: 'replace: copy it all' },
  { value: 'append', label: 'append: add rows' },
  { value: 'merge', label: 'merge: upsert changes' },
]

/** The modes to offer: merge only with the merge capability. */
export function modeOptions(capabilities: Capability[]) {
  return OPTIONS.filter((option) => option.value !== 'merge' || capabilities.includes('merge'))
}

/** A saved mode, as a table of items shows it. */
export const MODE_LABELS: Record<string, string> = {
  replace: 'replace: copied whole',
  append: 'append: rows added',
  merge: 'merge: changes upserted',
}
