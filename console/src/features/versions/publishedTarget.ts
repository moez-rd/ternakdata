import type {
  Environment,
  Ingestion,
  Job,
  PythonParameter,
  Transformation,
  Version,
  VersionChanges,
} from '@/api/client'
import type { TargetAccess } from '@/features/versions/permissions'

/**
 * A target whose code is published in versions: a transformation, a Python ingestion, or the
 * Python file or notebook of a job, whose code is in a workspace folder.
 */
export type VersionOwner = {
  project: string
  family: 'transformations' | 'ingestions' | 'jobs'
  id: string
}

/** The path of a target's main file in its workspace. */
export function mainFilePath(folder: string, main: string): string {
  return folder ? `${folder}/${main}` : main
}

/** Whether the packages of a version are still being installed. */
export function installing(environment: Pick<Environment, 'status'> | null | undefined): boolean {
  return environment?.status === 'queued' || environment?.status === 'building'
}

export interface PublishedTarget {
  readonly owner: VersionOwner
  readonly displayName: string
  /** The path of its main file in the folder it publishes. */
  readonly main: string
  readonly publishedVersion: number | null
  readonly parameters: readonly PythonParameter[]
  readonly access: TargetAccess
}

function accessOf({ run_as, use_permission }: TargetAccess): TargetAccess {
  return { run_as, use_permission }
}

/**
 * Every published target whose main file is `path` of the workspace with this id:
 * transformations first, then Python ingestions, then jobs with that Python file or notebook.
 */
export function targetsForWorkspaceFile(
  project: string,
  workspace: string,
  path: string,
  transformations: readonly Transformation[],
  ingestions: readonly Ingestion[],
  jobs: readonly Job[],
): PublishedTarget[] {
  const matchedTransformations: PublishedTarget[] = []
  for (const transformation of transformations) {
    if (
      transformation.code.kind !== 'workspace' ||
      transformation.code.workspace_id !== workspace
    ) {
      continue
    }
    const { folder, main } = transformation.code
    if (mainFilePath(folder, main) !== path) {
      continue
    }
    matchedTransformations.push({
      owner: { project, family: 'transformations', id: transformation.id },
      displayName: transformation.display_name,
      main,
      publishedVersion: transformation.published_version,
      parameters: transformation.kind === 'dbt' ? [] : transformation.settings.parameters,
      access: accessOf(transformation),
    })
  }

  const matchedIngestions: PublishedTarget[] = []
  for (const ingestion of ingestions) {
    if (ingestion.source.kind !== 'python' || ingestion.source.workspace_id !== workspace) {
      continue
    }
    const { folder, main } = ingestion.source
    if (mainFilePath(folder, main) !== path) {
      continue
    }
    matchedIngestions.push({
      owner: { project, family: 'ingestions', id: ingestion.id },
      displayName: ingestion.display_name,
      main,
      publishedVersion: ingestion.published_version,
      parameters: [],
      access: accessOf(ingestion),
    })
  }

  const matchedJobs: PublishedTarget[] = []
  for (const { id, display_name, script } of jobs) {
    if (script?.code.kind !== 'workspace' || script.code.workspace_id !== workspace) {
      continue
    }
    const { folder, main } = script.code
    if (mainFilePath(folder, main) !== path) {
      continue
    }
    matchedJobs.push({
      owner: { project, family: 'jobs', id },
      displayName: display_name,
      main,
      publishedVersion: script.published_version,
      // Each has a value in the job.
      parameters: [],
      access: accessOf(script),
    })
  }

  return [...matchedTransformations, ...matchedIngestions, ...matchedJobs]
}

export type PublishedCodeStatus =
  | 'not-published'
  | 'unpublished'
  | 'installing'
  | 'failed'
  | 'ready'

export interface PublishedCodeState {
  readonly status: PublishedCodeStatus
  readonly current: number | null
  readonly environment: Environment | null | undefined
  readonly unrunnable: boolean
  readonly why: string | undefined
  readonly needsOrchestrator: boolean
}

/**
 * Evaluates whether a target with published workspace code can run right now: it must have
 * a published version whose environment is neither installing nor failed.
 */
export function evaluatePublishedCode({
  published,
  current,
  versions,
  label,
}: {
  published: boolean
  current: number | null
  versions?: readonly Pick<Version, 'number' | 'environment'>[]
  label?: string
}): PublishedCodeState {
  if (!published) {
    return {
      status: 'not-published',
      current: null,
      environment: undefined,
      unrunnable: false,
      why: undefined,
      needsOrchestrator: false,
    }
  }
  if (current === null) {
    return {
      status: 'unpublished',
      current: null,
      environment: undefined,
      unrunnable: true,
      why: label
        ? `${label} has no published version: publish it first`
        : 'Publish a version first: runs run the published code',
      needsOrchestrator: false,
    }
  }
  const environment = versions?.find((version) => version.number === current)?.environment
  if (installing(environment)) {
    return {
      status: 'installing',
      current,
      environment,
      unrunnable: true,
      why: label
        ? `Installing packages of version ${current} of ${label}`
        : 'The packages of the published version are not installed',
      needsOrchestrator: true,
    }
  }
  if (environment?.status === 'failed') {
    return {
      status: 'failed',
      current,
      environment,
      unrunnable: true,
      why: label
        ? `Packages of version ${current} of ${label} failed to install`
        : 'The packages of the published version are not installed',
      needsOrchestrator: false,
    }
  }
  return {
    status: 'ready',
    current,
    environment,
    unrunnable: false,
    why: undefined,
    needsOrchestrator: false,
  }
}

/** Whether the target's main file is not in the workspace as it is in the version it runs. */
export function isMainFileChanged(
  { main }: Pick<PublishedTarget, 'main'>,
  changes: Pick<VersionChanges, 'added' | 'changed' | 'location_changed'>,
): boolean {
  return (
    changes.location_changed || changes.added.includes(main) || changes.changed.includes(main)
  )
}

/** Tooltip title for the workspace editor's Run control. `changed`: the open file is not as
 * published. */
export function editorRunTitle(
  target: PublishedTarget,
  code: PublishedCodeState,
  refusal?: string,
  changed = false,
): string {
  if (refusal) {
    return refusal
  }
  if (code.unrunnable && code.why) {
    return code.why
  }
  const run = `Run version ${target.publishedVersion} of ${target.displayName}`
  return changed ? `${run}, without what changed since` : run
}

/** Whether publishing now would create a meaningful new version. */
export function hasVersionChanges(
  changes: Pick<
    VersionChanges,
    'added' | 'changed' | 'removed' | 'location_changed' | 'environment_failed'
  >,
): boolean {
  return (
    changes.added.length + changes.changed.length + changes.removed.length > 0 ||
    changes.location_changed ||
    changes.environment_failed
  )
}

/** What changed in the code since the latest version, as "2 files changed since version 3".
 * Undefined when its files and their place are that version's. */
export function describeChanges({
  version,
  added,
  changed,
  removed,
  location_changed,
}: Pick<
  VersionChanges,
  'version' | 'added' | 'changed' | 'removed' | 'location_changed'
>): string | undefined {
  const files = added.length + changed.length + removed.length
  if (version === null || (files === 0 && !location_changed)) {
    return undefined
  }
  if (files === 0) {
    return `The file or folder to run changed since version ${version}`
  }
  const count = `${files} ${files === 1 ? 'file' : 'files'} changed since version ${version}`
  return location_changed ? `${count}, and so did the file or folder to run` : count
}
