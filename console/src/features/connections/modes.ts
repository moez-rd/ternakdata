import type { Capability } from '@/api/client'

/** How an item's rows land in its table, as every connector's `mode` takes it. */
export type Mode = 'replace' | 'append' | 'merge'

const OPTIONS: { value: Mode; label: string; detail: string }[] = [
  { value: 'replace', label: 'replace', detail: 'copy it all' },
  { value: 'append', label: 'append', detail: 'add rows' },
  { value: 'merge', label: 'merge', detail: 'upsert changes' },
]

/** The modes to offer: merge only with the merge capability. */
export function modeOptions(capabilities: Capability[]) {
  return OPTIONS.filter((option) => option.value !== 'merge' || capabilities.includes('merge'))
}
