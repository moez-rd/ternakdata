import { describe, expect, test } from 'bun:test'
import type { Environment, Ingestion, Job, PythonParameter, Transformation } from '@/api/client'
import {
  describeChanges,
  editorRunTitle,
  evaluatePublishedCode,
  hasVersionChanges,
  installing,
  isMainFileChanged,
  mainFilePath,
  targetsForWorkspaceFile,
} from './publishedTarget'

const access = {
  run_as: { id: 'a1', name: 'loader', enabled: true },
  use_permission: false,
}

function makeEnv(status: Environment['status']): Environment {
  return {
    hash: 'abc',
    status,
    error: status === 'failed' ? 'boom' : null,
    started_at: null,
    finished_at: null,
  }
}

function makeTransformation(overrides: {
  id: string
  display_name: string
  kind: 'dbt' | 'python' | 'notebook'
  code:
    | { kind: 'workspace'; workspace_id: string; folder: string; main: string }
    | { kind: 'git'; url: string; ref: string }
  published_version?: number | null
  parameters?: PythonParameter[]
}): Transformation {
  return {
    id: overrides.id,
    id: overrides.id,
    display_name: overrides.display_name,
    kind: overrides.kind,
    settings:
      overrides.kind === 'dbt'
        ? { project_dir: '' }
        : { main: 'run.py', parameters: overrides.parameters ?? [] },
    code: overrides.code,
    code_location: '',
    has_code_secret: false,
    catalog: 'main',
    namespace: 'analytics',
    published_version: overrides.published_version ?? null,
    ...access,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  } as unknown as Transformation
}

function makeIngestion(overrides: {
  id: string
  display_name: string
  source:
    | { kind: 'python'; workspace_id: string; folder: string; main: string; function: string }
    | { kind: 'postgres'; db_schema: string; tables: unknown[] }
  published_version?: number | null
}): Ingestion {
  return {
    id: overrides.id,
    id: overrides.id,
    display_name: overrides.display_name,
    connection: overrides.source.kind === 'python' ? null : 'pg',
    source: overrides.source,
    tables: [],
    published_version: overrides.published_version ?? null,
    ...access,
    catalog: 'main',
    namespace: 'raw',
    volume: null,
    folder: '',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  } as unknown as Ingestion
}

describe('mainFilePath', () => {
  test('joins folder and main file or returns main file at root', () => {
    expect(mainFilePath('', 'run.py')).toBe('run.py')
    expect(mainFilePath('pipelines/sales', 'dbt_project.yml')).toBe(
      'pipelines/sales/dbt_project.yml',
    )
  })
})

describe('installing', () => {
  test('returns true only for queued and building environments', () => {
    expect(installing(makeEnv('queued'))).toBe(true)
    expect(installing(makeEnv('building'))).toBe(true)
    expect(installing(makeEnv('ready'))).toBe(false)
    expect(installing(makeEnv('failed'))).toBe(false)
    expect(installing(null)).toBe(false)
    expect(installing(undefined)).toBe(false)
  })
})

describe('targetsForWorkspaceFile', () => {
  test('matches workspace transformations, Python ingestions and jobs, ordered transformations first', () => {
    const param: PythonParameter = { name: 'day', type: 'string', default: null }
    const transformations = [
      makeTransformation({
        id: 'dbt-sales',
        display_name: 'DBT Sales',
        kind: 'dbt',
        code: { kind: 'workspace', workspace_id: 'shared', folder: 'sales', main: 'dbt_project.yml' },
        published_version: 2,
      }),
      makeTransformation({
        id: 'py-etl',
        display_name: 'Python ETL',
        kind: 'python',
        code: { kind: 'workspace', workspace_id: 'shared', folder: 'etl', main: 'load.py' },
        published_version: 3,
        parameters: [param],
      }),
      makeTransformation({
        id: 'git-etl',
        display_name: 'Git ETL',
        kind: 'python',
        code: { kind: 'git', url: 'https://example.com/repo.git', ref: 'main' },
        published_version: null,
      }),
    ]
    const ingestions = [
      makeIngestion({
        id: 'py-ingest',
        display_name: 'Python Ingest',
        source: {
          kind: 'python',
          workspace_id: 'shared',
          folder: 'etl',
          main: 'load.py',
          function: 'source',
        },
        published_version: 1,
      }),
      makeIngestion({
        id: 'pg-ingest',
        display_name: 'PG Ingest',
        source: { kind: 'postgres', db_schema: 'public', tables: [] },
      }),
    ]

    const jobs = [
      {
        id: 'job-load',
        display_name: 'Load by hand',
        script: {
          code: { kind: 'workspace', workspace_id: 'shared', folder: '', main: 'etl/load.py' },
          published_version: 4,
          ...access,
        },
      },
      { id: 'job-ingest', display_name: 'Nightly', script: null },
    ] as unknown as Job[]

    expect(targetsForWorkspaceFile('demo', 'shared', 'etl/load.py', transformations, ingestions, jobs)).toEqual([
      {
        owner: { project: 'demo', family: 'transformations', id: 'py-etl' },
        displayName: 'Python ETL',
        main: 'load.py',
        publishedVersion: 3,
        parameters: [param],
        access,
      },
      {
        owner: { project: 'demo', family: 'ingestions', id: 'py-ingest' },
        displayName: 'Python Ingest',
        main: 'load.py',
        publishedVersion: 1,
        parameters: [],
        access,
      },
      {
        owner: { project: 'demo', family: 'jobs', id: 'job-load' },
        displayName: 'Load by hand',
        main: 'etl/load.py',
        publishedVersion: 4,
        parameters: [],
        access,
      },
    ])

    expect(
      targetsForWorkspaceFile('demo', 'shared', 'sales/dbt_project.yml', transformations, ingestions, jobs),
    ).toEqual([
      {
        owner: { project: 'demo', family: 'transformations', id: 'dbt-sales' },
        displayName: 'DBT Sales',
        main: 'dbt_project.yml',
        publishedVersion: 2,
        parameters: [],
        access,
      },
    ])

    expect(
      targetsForWorkspaceFile('demo', 'shared', 'missing.py', transformations, ingestions, jobs),
    ).toEqual([])
    // The same path in another workspace is another file.
    expect(
      targetsForWorkspaceFile('demo', 'reports', 'etl/load.py', transformations, ingestions, jobs),
    ).toEqual([])
  })
})

describe('evaluatePublishedCode', () => {
  test('handles not-published code', () => {
    expect(evaluatePublishedCode({ published: false, current: null })).toEqual({
      status: 'not-published',
      current: null,
      environment: undefined,
      unrunnable: false,
      why: undefined,
      needsOrchestrator: false,
    })
  })

  test('blocks unpublished targets with default and labeled reasons', () => {
    expect(evaluatePublishedCode({ published: true, current: null })).toEqual({
      status: 'unpublished',
      current: null,
      environment: undefined,
      unrunnable: true,
      why: 'Publish a version first: runs run the published code',
      needsOrchestrator: false,
    })
    expect(evaluatePublishedCode({ published: true, current: null, label: 'Orders' }).why).toBe(
      'Orders has no published version: publish it first',
    )
  })

  test('blocks queued and building environments and flags needsOrchestrator', () => {
    for (const status of ['queued', 'building'] as const) {
      const state = evaluatePublishedCode({
        published: true,
        current: 2,
        versions: [{ number: 2, environment: makeEnv(status) }],
      })
      expect(state.status).toBe('installing')
      expect(state.unrunnable).toBe(true)
      expect(state.needsOrchestrator).toBe(true)
      expect(state.why).toBe('The packages of the published version are not installed')

      const labeled = evaluatePublishedCode({
        published: true,
        current: 2,
        versions: [{ number: 2, environment: makeEnv(status) }],
        label: 'Orders',
      })
      expect(labeled.why).toBe('Installing packages of version 2 of Orders')
    }
  })

  test('blocks failed environments without requiring an orchestrator', () => {
    const state = evaluatePublishedCode({
      published: true,
      current: 4,
      versions: [{ number: 4, environment: makeEnv('failed') }],
      label: 'Orders',
    })
    expect(state.status).toBe('failed')
    expect(state.unrunnable).toBe(true)
    expect(state.needsOrchestrator).toBe(false)
    expect(state.why).toBe('Packages of version 4 of Orders failed to install')
  })

  test('marks ready when environment is ready, null, or versions are still loading', () => {
    expect(
      evaluatePublishedCode({
        published: true,
        current: 1,
        versions: [{ number: 1, environment: makeEnv('ready') }],
      }).status,
    ).toBe('ready')
    expect(
      evaluatePublishedCode({
        published: true,
        current: 1,
        versions: [{ number: 1, environment: null }],
      }).status,
    ).toBe('ready')
    expect(
      evaluatePublishedCode({
        published: true,
        current: 1,
        versions: undefined,
      }).status,
    ).toBe('ready')
  })
})

describe('editorRunTitle', () => {
  const target = {
    owner: { project: 'demo', family: 'ingestions' as const, id: 'py-ingest' },
    displayName: 'Python Ingest',
    main: 'load.py',
    publishedVersion: 3,
    parameters: [],
    access,
  }

  test('uses disabled reason when unrunnable and version label when ready', () => {
    const failed = evaluatePublishedCode({
      published: true,
      current: 3,
      versions: [{ number: 3, environment: makeEnv('failed') }],
      label: target.displayName,
    })
    expect(editorRunTitle(target, failed)).toBe(
      'Packages of version 3 of Python Ingest failed to install',
    )

    const ready = evaluatePublishedCode({
      published: true,
      current: 3,
      versions: [{ number: 3, environment: makeEnv('ready') }],
      label: target.displayName,
    })
    expect(editorRunTitle(target, ready)).toBe('Run version 3 of Python Ingest')
    expect(editorRunTitle(target, ready, 'Not yours')).toBe('Not yours')
    expect(editorRunTitle(target, ready, undefined, true)).toBe(
      'Run version 3 of Python Ingest, without what changed since',
    )
  })
})

test('isMainFileChanged looks at the main file, not at the others of its folder', () => {
  const main = 'daily/report.py'
  const none = { added: [], changed: [], location_changed: false }

  expect(isMainFileChanged({ main }, none)).toBe(false)
  expect(isMainFileChanged({ main }, { ...none, changed: ['report.py', 'daily/dates.py'] })).toBe(
    false,
  )
  expect(isMainFileChanged({ main }, { ...none, changed: [main] })).toBe(true)
  expect(isMainFileChanged({ main }, { ...none, added: [main] })).toBe(true)
  expect(isMainFileChanged({ main }, { ...none, location_changed: true })).toBe(true)
})

describe('hasVersionChanges', () => {
  const empty = {
    added: [],
    changed: [],
    removed: [],
    location_changed: false,
    environment_failed: false,
  }

  test('detects file changes, location changes, and failed environments', () => {
    expect(hasVersionChanges(empty)).toBe(false)
    expect(hasVersionChanges({ ...empty, added: ['a.py'] })).toBe(true)
    expect(hasVersionChanges({ ...empty, changed: ['a.py'] })).toBe(true)
    expect(hasVersionChanges({ ...empty, removed: ['a.py'] })).toBe(true)
    expect(hasVersionChanges({ ...empty, location_changed: true })).toBe(true)
    expect(hasVersionChanges({ ...empty, environment_failed: true })).toBe(true)
  })
})

test('describeChanges counts the files, and names another place', () => {
  const changes = {
    version: 3,
    added: [] as string[],
    changed: [] as string[],
    removed: [] as string[],
    location_changed: false,
  }
  expect(describeChanges(changes)).toBeUndefined()
  expect(describeChanges({ ...changes, changed: ['a.py'] })).toBe('1 file changed since version 3')
  expect(describeChanges({ ...changes, added: ['a.py'], removed: ['b.py'] })).toBe(
    '2 files changed since version 3',
  )
  expect(describeChanges({ ...changes, location_changed: true })).toBe(
    'The file or folder to run changed since version 3',
  )
  expect(describeChanges({ ...changes, added: ['a.py'], location_changed: true })).toBe(
    '1 file changed since version 3, and so did the file or folder to run',
  )
})
