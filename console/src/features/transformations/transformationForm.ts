import type { CodeSource, Transformation, TransformationKind, TransformationUpdate } from '@/api/client'
import { initial, type JsonSchema, type Values } from '../../lib/jsonSchema'

/** What the create and edit forms of a transformation hold. */
export interface TransformationValues {
  /** null until typed: then it follows the code. */
  displayName: string | null
  /** The code source's settings, with its kind. */
  code: Values
  /** A new secret of the code source; '' keeps the saved one. */
  secret: string
  /** Removes the saved secret. */
  removeSecret: boolean
  /** dbt's settings. */
  settings: Values
  catalog: string
  namespace: string
  /** The id of the service account its runs run as; '' until picked. */
  runAs: string
}

/** New code settings of `source`, from its schema's defaults; code from a workspace starts in
 * the one with this id. */
export function newCode(source: CodeSource, workspace: string): Values {
  return {
    ...(initial(source.settings_schema as JsonSchema) as Values),
    kind: source.kind,
    ...(source.kind === 'workspace' && { workspace_id: workspace }),
  }
}

/** New settings of `kind`, from its schema's defaults. */
export function newSettings(kind: TransformationKind): Values {
  return initial(kind.settings_schema as JsonSchema) as Values
}

/** A transformation as the edit form opens with it. */
export function valuesOf(transformation: Transformation): TransformationValues {
  return {
    displayName: transformation.display_name,
    code: transformation.code,
    secret: '',
    removeSecret: false,
    settings: transformation.settings as Values,
    catalog: transformation.catalog,
    namespace: transformation.namespace,
    runAs: transformation.run_as.id,
  }
}

/** The request that changes a transformation to `values`; with its kind, the one that
 * creates it. */
export function requestOf(values: TransformationValues & { displayName: string }): TransformationUpdate {
  const { code } = values
  return {
    display_name: values.displayName,
    code: code as TransformationUpdate['code'],
    // Empty removes the saved secret; null keeps it.
    code_secret: values.secret || (values.removeSecret ? '' : null),
    settings: settingsToSave(values.settings, code),
    catalog: values.catalog,
    namespace: values.namespace,
    run_as_id: values.runAs,
  }
}

/** Why the code cannot be saved yet, or null. The API checks this and more. */
export function codeProblem({ code }: Pick<TransformationValues, 'code'>): string | null {
  return code.kind === 'workspace' && !isProjectFile(String(code.main ?? ''))
    ? 'pick the main file'
    : null
}

/** Whether a file (a path below the code's folder) can be the main file: a dbt project's
 * dbt_project.yml. */
export function isProjectFile(path: string): boolean {
  return path === 'dbt_project.yml' || path.endsWith('/dbt_project.yml')
}

/** The settings that the main file of workspace code decides, which the form leaves out: none
 * in a repository. */
export function derivedSettings(code: Values): string[] {
  return code.kind === 'workspace' ? ['project_dir'] : []
}

/** The settings to save. The control plane refuses a project folder that is not the main
 * file's. */
function settingsToSave(settings: Values, { kind, main }: Values): Values {
  return kind === 'workspace' && typeof main === 'string'
    ? { ...settings, project_dir: main.slice(0, Math.max(main.lastIndexOf('/'), 0)) }
    : settings
}

/** A name for a transformation from its code: the project's folder, or the repository's name. */
export function titleOf({ code, settings }: Pick<TransformationValues, 'code' | 'settings'>): string {
  const place = code.kind === 'git' ? String(code.url ?? '').replace(/\.git$/, '') : code.folder
  const { project_dir } = settingsToSave(settings, code)
  return `${place ?? ''}/${project_dir ?? ''}`.split('/').filter(Boolean).pop() ?? ''
}
