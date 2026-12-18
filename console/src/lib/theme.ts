export type Theme = 'system' | 'light' | 'dark'

/** Also read by the script in index.html, which sets the class before the first paint. */
const STORAGE_KEY = 'ternakdata:theme'

/** The theme picked in this browser; `system` follows the operating system's setting. */
export function loadTheme(): Theme {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY)
    return saved === 'light' || saved === 'dark' ? saved : 'system'
  } catch {
    return 'system'
  }
}

/** Applies a theme with the `.light` or `.dark` class on `<html>` (see index.css) and keeps it. */
export function saveTheme(theme: Theme) {
  const root = document.documentElement
  root.classList.toggle('light', theme === 'light')
  root.classList.toggle('dark', theme === 'dark')
  try {
    if (theme === 'system') {
      window.localStorage.removeItem(STORAGE_KEY)
    } else {
      window.localStorage.setItem(STORAGE_KEY, theme)
    }
  } catch {
    // Ignore storage failures (for example, restricted browsing modes).
  }
}
