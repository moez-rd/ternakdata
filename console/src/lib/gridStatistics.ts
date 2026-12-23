const STORAGE_KEY = 'ternakdata:grid-statistics'

/** Whether the statistics of data grids were last folded in this browser. One choice for every grid. */
export function loadStatisticsFolded(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === 'folded'
  } catch {
    return false
  }
}

/** Remembers whether the statistics are folded, for every data grid in this browser. */
export function saveStatisticsFolded(folded: boolean) {
  try {
    if (folded) {
      window.localStorage.setItem(STORAGE_KEY, 'folded')
    } else {
      window.localStorage.removeItem(STORAGE_KEY)
    }
  } catch {
    // Ignore storage failures (for example, restricted browsing modes).
  }
}
