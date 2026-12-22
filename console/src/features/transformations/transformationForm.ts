import type { CodeSource, PythonParameter, Transformation, TransformationKind, TransformationUpdate } from '@/api/client'
import { initial, type JsonSchema, type Values } from '../../lib/jsonSchema'
import { acceptsMain, settingsToSave, usesPythonSettings } from './kinds'

/** What the create and edit forms of a transformation hold. */
export interface TransformationValues {
  /** null until typed: then it follows the code. */
  displayName: string | null
  kind: string
  /** The code source's settings, with its kind. */
  code: Values
  /** A new secret of the code source; '' keeps the saved one. */
  secret: string
  /** Removes the saved secret. */
  removeSecret: boolean
  /** The kind's settings. */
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
    kind: transformation.kind,
    code: transformation.code,
    secret: '',
    removeSecret: false,
    settings: transformation.settings as Values,
    catalog: transformation.catalog,
    namespace: transformation.namespace,
    runAs: transformation.run_as.id,
  }
}

/** The request that changes a transformation to `values`; with their kind, the one that
 * creates it. */
export function requestOf(values: TransformationValues & { displayName: string }): TransformationUpdate {
  const { kind, code, catalog } = values
  return {
    display_name: values.displayName,
    code: code as TransformationUpdate['code'],
    // Empty removes the saved secret; null keeps it.
    code_secret: values.secret || (values.removeSecret ? '' : null),
    settings: settingsToSave(kind, values.settings, code, catalog),
    catalog,
    namespace: values.namespace,
    run_as_id: values.runAs,
  }
}

/** Why the code cannot be saved yet, or null. The API checks this and more. */
export function codeProblem({ kind, code }: Pick<TransformationValues, 'kind' | 'code'>): string | null {
  const main = typeof code.main === 'string' ? code.main : ''
  return code.kind === 'workspace' && (!main || !acceptsMain(kind, main))
    ? 'pick the main file'
    : null
}

/** Why the settings cannot be saved yet, or null: in a repository, the main file is typed. */
export function settingsProblem({
  kind,
  code,
  settings,
}: Pick<TransformationValues, 'kind' | 'code' | 'settings'>): string | null {
  if (code.kind === 'workspace' || !usesPythonSettings(kind) || acceptsMain(kind, String(settings.main))) {
    return null
  }
  return `name a ${kind === 'notebook' ? '.ipynb' : '.py'} file as the main file`
}

/** A name for a transformation from its code: a dbt project's folder, or a file without its
 * extension. The repository's or the folder's for one that says nothing, as main.py. */
export function titleOf({
  kind,
  code,
  settings,
}: Pick<TransformationValues, 'kind' | 'code' | 'settings'>): string {
  const place = code.kind === 'git' ? String(code.url ?? '').replace(/\.git$/, '') : code.folder
  const { project_dir: folder, main } = settingsToSave(kind, settings, code, '')
  const parts = `${place ?? ''}/${(kind === 'dbt' ? folder : main) ?? ''}`.split('/').filter(Boolean)
  const last = (parts.pop() ?? '').replace(/\.(py|ipynb)$/, '')
  return last === 'main' ? (parts.pop() ?? last) : last
}

/** A parameter as text: "day (date = 2026-12-31)". */
export function parameterText({ name, type, default: value }: PythonParameter): string {
  return `${name} (${type}${value == null ? '' : ` = ${value}`})`
}
