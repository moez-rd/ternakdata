import { useState } from 'react'

/** Whether a form's values differ from those it opened with. They must be plain JSON data. */
export function useDirty(values: unknown): boolean {
  const now = JSON.stringify(values)
  const [first] = useState(now)
  return now !== first
}
