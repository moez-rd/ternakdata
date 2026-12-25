import { formatDateTime } from '@/lib/format'

/** A time in a sentence, on one line. */
export function When({ at }: { at: string }) {
  return <span className="whitespace-nowrap">{formatDateTime(at)}</span>
}
