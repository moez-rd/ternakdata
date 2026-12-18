const STORAGE_KEY = 'ternakdata:sidebar'

/** Whether the sidebar was left collapsed to its icon rail in this browser. */
export function loadSidebarCollapsed(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === 'collapsed'
  } catch {
    return false
  }
}

/** Remembers the sidebar's width for the pages that are not editors. */
export function saveSidebarCollapsed(collapsed: boolean) {
  try {
    if (collapsed) {
      window.localStorage.setItem(STORAGE_KEY, 'collapsed')
    } else {
      window.localStorage.removeItem(STORAGE_KEY)
    }
  } catch {
    // Ignore storage failures (for example, restricted browsing modes).
  }
}
