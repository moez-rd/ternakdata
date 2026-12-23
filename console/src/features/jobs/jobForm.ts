import type {
  AfterTrigger,
  DbtRunRequest,
  IngestionRunRequest,
  Job,
  JobCreate,
  JobRunRequest,
  JobUpdate,
  ParameterType,
  PythonRunRequest,
  ScheduleTrigger,
  ScriptCreate,
  ScriptParameter,
  ScriptUpdate,
  Transformation,
  TransformationRunRequest,
  Workspace,
} from '@/api/client'
import { isIdentifier } from '../../lib/names'
import { initialValues, parametersOf, type ParameterValues } from '../transformations/parameters'
import { mainFilePath } from '../versions/publishedTarget'
import { parentOf, sharedWorkspaceId } from '../workspaces/workspacePaths'
import {
  BROWSER_TIMEZONE,
  isRunnable,
  parseTargetKey,
  targetKeyOf,
  type TargetKey,
} from './jobs'

export type TriggerDraft =
  | { kind: 'schedule'; cron: string; timezone: string }
  | { kind: 'after'; target: TargetKey }

export type Command = DbtRunRequest['command']

/** What each run of an ingestion or a transformation does. */
export interface EachRun {
  /** An ingestion's tables to copy; null: all of them, as the ingestion has them at each run. */
  tables: string[] | null
  command: Command
  select: string
  exclude: string
  fullRefresh: boolean
  /** The parameter values of a Python transformation. */
  values: ParameterValues
}

/** When a job runs, and what happens when a run fails. */
export interface RunPlan {
  triggers: TriggerDraft[]
  retries: number
  retryDelay: number
}

/** A parameter as the form edits it, its value as text. */
export interface ParameterDraft {
  name: string
  type: ParameterType
  value: string
}

/** Where a job's Python file or notebook is. Both places are kept, so that looking at the other
 * one loses nothing. */
export interface CodeValues {
  from: 'workspace' | 'git'
  /** The shared workspace's id. */
  workspace: string
  /** The file's path in the workspace; '' until picked. */
  file: string
  /** The folder to publish, one that the file is in: '' for the whole workspace, null for the
   * file's own. */
  folder: string | null
  url: string
  ref: string
  /** The file's path in the repository. */
  gitFile: string
  /** A new access token; '' keeps the saved one. */
  token: string
  /** Removes the saved token. */
  removeToken: boolean
}

/** What the form that creates or changes a job holds. */
export interface JobFormValues extends RunPlan {
  displayName: string
  runs: 'script' | 'ingestion' | 'transformation'
  code: CodeValues
  parameters: ParameterDraft[]
  /** The service account's id; '' until picked. */
  runAs: string
  /** Where tables named alone are; '' for none. */
  catalog: string
  namespace: string
  ingestion: string
  transformation: string
  each: EachRun
}

export const MAX_PARAMETERS = 20
export const MAX_TRIGGERS = 20

export const newSchedule = (): TriggerDraft => ({
  kind: 'schedule',
  cron: '0 2 * * *',
  timezone: BROWSER_TIMEZONE,
})

/** What Run does: all of an ingestion or a transformation. */
export function newEachRun(transformation?: Transformation): EachRun {
  return {
    tables: null,
    command: 'build',
    select: '',
    exclude: '',
    fullRefresh: false,
    values: transformation ? initialValues(parametersOf(transformation)) : {},
  }
}

/** What each run of a saved job does. */
export function eachRunOf(job: Job, transformation?: Transformation): EachRun {
  const saved = job.parameters as Partial<IngestionRunRequest & DbtRunRequest & PythonRunRequest>
  return {
    tables: saved.tables ?? null,
    command: saved.command ?? 'build',
    select: (saved.select ?? []).join(' '),
    exclude: (saved.exclude ?? []).join(' '),
    fullRefresh: saved.full_refresh ?? false,
    values: transformation
      ? initialValues(parametersOf(transformation), saved.parameters)
      : {},
  }
}

export function planOf(job: Job): RunPlan {
  return {
    triggers: job.triggers.flatMap((trigger): TriggerDraft[] => {
      if (trigger.kind === 'schedule') {
        return [
          { kind: 'schedule', cron: trigger.cron ?? '', timezone: trigger.timezone ?? 'UTC' },
        ]
      }
      return trigger.target ? [{ kind: 'after', target: targetKeyOf(trigger.target) }] : []
    }),
    retries: job.retries,
    retryDelay: job.retry_delay_seconds,
  }
}

/** The run request of an ingestion, or of a transformation of this kind. */
export function eachRunRequest(
  each: EachRun,
  target: 'ingestion' | Transformation['kind'],
): IngestionRunRequest | TransformationRunRequest {
  switch (target) {
    case 'ingestion':
      return { tables: each.tables, full_refresh: each.fullRefresh }
    case 'dbt':
      return {
        command: each.command,
        select: words(each.select),
        exclude: words(each.exclude),
        full_refresh: each.command !== 'test' && each.fullRefresh,
      }
    default:
      return { parameters: each.values }
  }
}

function planRequest({ triggers, retries, retryDelay }: RunPlan) {
  return {
    retries,
    retry_delay_seconds: retryDelay,
    triggers: triggers.map((trigger): ScheduleTrigger | AfterTrigger =>
      trigger.kind === 'schedule'
        ? trigger
        : { kind: 'after', target: parseTargetKey(trigger.target) },
    ),
  }
}

/** Code to pick yet, in the shared workspace with this id. */
export function newCode(workspace: string): CodeValues {
  return {
    from: 'workspace',
    workspace,
    file: '',
    folder: null,
    url: '',
    ref: 'main',
    gitFile: '',
    token: '',
    removeToken: false,
  }
}

/** The search params of the page that creates a job: the file to start with. */
export interface NewJobSearch {
  /** The shared workspace's id. */
  workspace?: string
  /** The file's path in it. The folder to publish follows from it. */
  file?: string
}

export function newJobSearch(search: Record<string, unknown>): NewJobSearch {
  const { workspace, file } = search
  // Set also when undefined: the router keeps the value of the address for a key left out.
  return {
    workspace: typeof workspace === 'string' ? workspace : undefined,
    file: typeof file === 'string' ? file : undefined,
  }
}

/** The code that the search params name, without what is not there or cannot be picked in the
 * form. `files` are the paths in the file's folder. */
export function codeOfSearch(
  { workspace, file }: NewJobSearch,
  workspaces: readonly Pick<Workspace, 'id' | 'private' | 'builtin'>[],
  files: readonly string[],
): CodeValues {
  if (!workspaces.some(({ id, private: isPrivate }) => id === workspace && !isPrivate)) {
    return newCode(sharedWorkspaceId(workspaces))
  }
  const isThere = file !== undefined && isRunnable(file) && files.includes(file)
  return { ...newCode(workspace ?? ''), file: isThere ? file : '' }
}

/** The folder of the workspace that is published with the file, as the API takes it: '' for
 * the whole workspace. */
export function publishedFolder({ file, folder }: Pick<CodeValues, 'file' | 'folder'>): string {
  return folder ?? parentOf(file).replace(/\/$/, '')
}

/** What picking another file changes: the folder to publish stays while the file is in it. */
export function withFile(
  { folder }: Pick<CodeValues, 'folder'>,
  file: string,
): Pick<CodeValues, 'file' | 'folder'> {
  return { file, folder: folder && !file.startsWith(`${folder}/`) ? null : folder }
}

/** A saved job, as the form that changes it opens with it. `transformation` is the one it runs. */
export function valuesOf(job: Job, transformation?: Transformation): JobFormValues {
  const { script, target } = job
  return {
    displayName: job.display_name,
    runs: target.kind,
    code: script ? codeOf(script.code) : newCode(''),
    parameters: Array.isArray(job.parameters) ? job.parameters.map(draftOf) : [],
    runAs: script?.run_as.id ?? '',
    catalog: script?.catalog ?? '',
    namespace: script?.namespace ?? '',
    ingestion: target.kind === 'ingestion' ? target.id : '',
    transformation: target.kind === 'transformation' ? target.id : '',
    each: script ? newEachRun() : eachRunOf(job, transformation),
    ...planOf(job),
  }
}

function codeOf(code: NonNullable<Job['script']>['code']): CodeValues {
  if (code.kind === 'git') {
    return { ...newCode(''), from: 'git', url: code.url, ref: code.ref, gitFile: code.main }
  }
  const file = mainFilePath(code.folder, code.main)
  const isOwn = code.folder === publishedFolder({ file, folder: null })
  return { ...newCode(code.workspace_id), file, folder: isOwn ? null : code.folder }
}

/** Whether the form names another file or place of the code than the saved job. */
export function isCodeMoved(job: Job, values: JobFormValues): boolean {
  return job.script !== null && !same(scriptOf(valuesOf(job)).code, scriptOf(values).code)
}

/** Whether the form names another repository. The control plane keeps the saved token for the
 * same one only. */
export function isRepositoryMoved(job: Job, { code }: JobFormValues): boolean {
  return job.script?.code.kind === 'git' && code.url.trim() !== job.script.code.url
}

/** The body that changes the saved job to `values`: only what differs, so that what this form
 * does not hold, or someone else changed meanwhile, stays. `transformation` is the one it runs. */
export function changesOf(
  job: Job,
  values: JobFormValues,
  transformation?: Transformation,
): JobUpdate {
  const kind = transformation?.kind
  const { script: scriptBefore, ...before } = requestOf(valuesOf(job, transformation), kind)
  const { script: scriptNow, ...now } = requestOf(values, kind)
  const script = scriptBefore && scriptNow && scriptChanges(job, scriptBefore, scriptNow, values)
  return { ...differing(before, now), ...(script && Object.keys(script).length > 0 && { script }) }
}

function scriptChanges(
  job: Job,
  before: ScriptCreate,
  now: ScriptCreate,
  values: JobFormValues,
): ScriptUpdate {
  const { code, run_as_id } = differing(before, now)
  const { from, token, removeToken } = values.code
  const saved = job.script?.code
  // The form does not show the user name that goes with the token.
  const username = saved?.kind === 'git' && !isRepositoryMoved(job, values) ? saved.username : null
  const isPlaceMoved = before.catalog !== now.catalog || before.namespace !== now.namespace
  return {
    ...(code && { code: code.kind === 'git' && username ? { ...code, username } : code }),
    ...(from === 'git' && (token || removeToken) && { code_secret: token }),
    ...(run_as_id && { run_as_id }),
    ...(isPlaceMoved && { catalog: now.catalog, namespace: now.namespace }),
  }
}

/** The fields of `now` that are not as `before`. */
function differing<T extends object>(before: T, now: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(now).filter(([name, value]) => !same(value, before[name as keyof T])),
  ) as Partial<T>
}

/** Whether two values of plain JSON data, made by the same function, are equal. */
function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b)
}

/** The body that creates the job. `transformation` is the kind of the picked one. */
export function requestOf(
  values: JobFormValues,
  transformation: Transformation['kind'] = 'dbt',
): JobCreate {
  const shared = {
    display_name: values.displayName.trim(),
    enabled: true,
    ...planRequest(values),
  }
  if (values.runs === 'script') {
    return {
      ...shared,
      script: scriptOf(values),
      parameters: values.parameters.map(parameterOf),
    }
  }
  return {
    ...shared,
    target: { kind: values.runs, id: values[values.runs] },
    parameters: {
      ...eachRunRequest(values.each, values.runs === 'ingestion' ? 'ingestion' : transformation),
    },
  }
}

function scriptOf({ code, runAs, catalog, namespace }: JobFormValues): ScriptCreate {
  const place = {
    run_as_id: runAs,
    catalog: catalog || null,
    namespace: catalog ? namespace.trim() : null,
  }
  if (code.from === 'git') {
    return {
      code: {
        kind: 'git',
        url: code.url.trim(),
        ref: code.ref.trim(),
        main: code.gitFile.trim(),
      },
      code_secret: code.token || null,
      ...place,
    }
  }
  const folder = publishedFolder(code)
  return {
    code: {
      kind: 'workspace',
      workspace_id: code.workspace,
      folder,
      main: folder ? code.file.slice(folder.length + 1) : code.file,
    },
    ...place,
  }
}

function parameterOf({ name, type, value }: ParameterDraft): ScriptParameter {
  switch (type) {
    case 'integer':
    case 'number':
      return { name, type, value: Number(value) }
    case 'boolean':
      return { name, type, value: value === 'true' }
    default:
      return { name, type, value }
  }
}

/** A saved parameter, as a form edits it. */
export function draftOf({ name, type, value }: ScriptParameter): ParameterDraft {
  return { name, type, value: String(value) }
}

/** The body that runs a job once with these values for its parameters. */
export function runRequestOf(drafts: readonly ParameterDraft[]): JobRunRequest {
  return {
    parameters: Object.fromEntries(drafts.map(parameterOf).map(({ name, value }) => [name, value])),
  }
}

/** The parameter with another type: a value that the new type does not take starts anew. */
export function withType(parameter: ParameterDraft, type: ParameterType): ParameterDraft {
  const changed = { ...parameter, type }
  if (type === 'boolean') {
    return { ...changed, value: 'false' }
  }
  return parameter.type === 'boolean' || valueProblem(changed) ? { ...changed, value: '' } : changed
}

/** What is wrong with each field, to show under it. Without what the fields themselves check,
 * such as an empty repository. */
export interface JobProblems {
  displayName?: string
  file?: string
  runAs?: string
  namespace?: string
  target?: string
  tables?: string
  /** One for each parameter. */
  parameters: { name?: string; value?: string }[]
}

/** What the API would refuse, by field. Fields of a card that is hidden do not count. */
export function problemsOf(values: JobFormValues): JobProblems {
  const problems: JobProblems = { parameters: [] }
  if (values.displayName.trim() === '') {
    problems.displayName = 'Enter a display name.'
  }
  if (values.runs !== 'script') {
    if (values[values.runs] === '') {
      problems.target = `Pick ${values.runs === 'ingestion' ? 'an ingestion' : 'a transformation'}.`
    }
    if (values.runs === 'ingestion' && values.each.tables?.length === 0) {
      problems.tables = 'Pick at least one table.'
    }
    return problems
  }
  if (values.code.from === 'workspace' && !isRunnable(values.code.file)) {
    problems.file = 'Pick the file to run.'
  }
  if (values.runAs === '') {
    problems.runAs = 'Pick a service account.'
  }
  if (values.catalog && !isIdentifier(values.namespace.trim())) {
    problems.namespace =
      values.namespace.trim() === ''
        ? 'Enter a namespace.'
        : 'Use letters, digits and underscores, and start with a letter.'
  }
  const names = values.parameters.map(({ name }) => name)
  problems.parameters = values.parameters.map((parameter, index) => ({
    name: !/^[a-z_][a-z0-9_]*$/.test(parameter.name)
      ? 'Use small letters, digits and _, and do not start with a digit.'
      : names.indexOf(parameter.name) < index
        ? 'Another parameter has this name.'
        : undefined,
    value: valueProblem(parameter),
  }))
  return problems
}

export function hasProblems({ parameters, ...fields }: JobProblems): boolean {
  return (
    Object.values(fields).some(Boolean) || parameters.some(({ name, value }) => name || value)
  )
}

/** What is wrong with the parameter's value, to show under it. */
export function valueProblem({ type, value }: ParameterDraft): string | undefined {
  switch (type) {
    case 'integer':
      return /^\s*[+-]?\d+\s*$/.test(value) && Number.isSafeInteger(Number(value))
        ? undefined
        : 'Enter a whole number.'
    case 'number':
      return value.trim() !== '' && Number.isFinite(Number(value))
        ? undefined
        : 'Enter a number, as in 12.5.'
    case 'date':
      return /^\d{4}-\d{2}-\d{2}$/.test(value) ? undefined : 'Pick a date.'
    default:
      return undefined
  }
}

/** "a  b c" as ["a", "b", "c"]. */
function words(text: string): string[] {
  return text.split(/\s+/).filter(Boolean)
}
