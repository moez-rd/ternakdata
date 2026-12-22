import type { Values } from '@/lib/jsonSchema'

/**
 * What each kind of transformation takes as its main file, and the setting a workspace main
 * file decides: the control plane refuses a main file that disagrees with it.
 */
const MAIN_FILES: Record<string, { accepts: (path: string) => boolean; setting: string; hint: string }> = {
  dbt: {
    accepts: (path) => path === 'dbt_project.yml' || path.endsWith('/dbt_project.yml'),
    setting: 'project_dir',
    hint: "The project's dbt_project.yml.",
  },
  python: {
    accepts: (path) => path.endsWith('.py'),
    setting: 'main',
    hint: 'The .py file each run runs.',
  },
  notebook: {
    accepts: (path) => path.endsWith('.ipynb'),
    setting: 'main',
    hint: 'The notebook each run runs.',
  },
}

/** Whether the kind takes a Python transformation's settings: catalogs it reads and writes,
 * and parameters. */
export function usesPythonSettings(kind: string): boolean {
  return kind === 'python' || kind === 'notebook'
}

/** Whether a file (a path below the code's folder) can be the kind's main file. */
export function acceptsMain(kind: string, path: string): boolean {
  return MAIN_FILES[kind]?.accepts(path) ?? true
}

export function mainHint(kind: string): string {
  return MAIN_FILES[kind]?.hint ?? ''
}

/** The settings the code's main file decides, which the kind's form leaves out: none in a
 * repository. */
export function derivedSettings(kind: string, code: Values): string[] {
  const main = MAIN_FILES[kind]
  return main && code.kind === 'workspace' ? [main.setting] : []
}

/**
 * The settings to save: with workspace code, the main file decides its setting; a Python or
 * notebook transformation's own catalog is never among the others it names.
 */
export function settingsToSave(kind: string, settings: Values, code: Values, catalog: string): Values {
  const saved = { ...settings }
  const main = code.kind === 'workspace' && typeof code.main === 'string' ? code.main : null
  if (kind === 'dbt' && main !== null) {
    saved.project_dir = main.includes('/') ? main.slice(0, main.lastIndexOf('/')) : ''
  }
  if (usesPythonSettings(kind)) {
    if (main !== null) {
      saved.main = main
    }
    for (const list of ['reads', 'writes']) {
      saved[list] = ((saved[list] as string[] | undefined) ?? []).filter((name) => name !== catalog)
    }
  }
  return saved
}
