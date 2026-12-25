import { useSyncExternalStore } from 'react'

const STORAGE_KEY = 'ternakdata:backupsOff'

function load(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY)
  } catch {
    return null
  }
}

// Kept here too, for a browser that stores nothing.
let dismissed = load()
const listeners = new Set<() => void>()

function subscribe(listener: () => void) {
  // Another tab dismissed it.
  const onStorage = (event: StorageEvent) => {
    if (event.key === STORAGE_KEY) {
      dismissed = event.newValue
      listener()
    }
  }
  listeners.add(listener)
  window.addEventListener('storage', onStorage)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', onStorage)
  }
}

/** The `off_since` whose warning that backups are off was dismissed in this browser. When they
 * were on in between, it is another one, and the warning is back. */
export const useDismissedOff = () => useSyncExternalStore(subscribe, () => dismissed)

export function dismissOff(offSince: string) {
  dismissed = offSince
  try {
    window.localStorage.setItem(STORAGE_KEY, offSince)
  } catch {
    // Ignore storage failures (for example, restricted browsing modes).
  }
  listeners.forEach((listener) => listener())
}
