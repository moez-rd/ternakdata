import type { Project } from '../api/client'

const STORAGE_KEY = 'ternakdata:lastProject'

/** Reads the last opened project slug from browser storage, if available. */
export function loadLastProject(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY)
  } catch {
    return null
  }
}

/** Remembers the most recently opened project slug across sessions. */
export function saveLastProject(slug: string) {
  try {
    window.localStorage.setItem(STORAGE_KEY, slug)
  } catch {
    // Ignore storage failures (for example, restricted browsing modes).
  }
}

/** Picks the last opened project when still accessible, or else the first project. */
export function pickDefaultProject(projects: Project[]): Project | undefined {
  if (projects.length === 0) {
    return undefined
  }
  const saved = loadLastProject()
  if (saved) {
    const match = projects.find((project) => project.slug === saved)
    if (match) {
      return match
    }
  }
  return projects[0]
}
