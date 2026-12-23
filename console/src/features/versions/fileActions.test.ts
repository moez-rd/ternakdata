import { describe, expect, test } from 'bun:test'
import type { Ingestion, Job, Transformation } from '@/api/client'
import { fileActions } from './fileActions'

const access = (use_permission: boolean) => ({
  run_as: { id: 'a1', name: 'reports', enabled: true },
  use_permission,
})
const inShared = (path: string) => {
  const slash = path.lastIndexOf('/')
  return {
    kind: 'workspace',
    workspace_id: 'shared',
    folder: path.slice(0, Math.max(slash, 0)),
    main: path.slice(slash + 1),
  }
}

const job = (id: string, code: object, use_permission = false) =>
  ({
    id,
    display_name: id,
    script: { code, published_version: 1, ...access(use_permission) },
  }) as unknown as Job

const DBT = {
  id: 'mart',
  display_name: 'mart',
  kind: 'dbt',
  code: inShared('dbt/dbt_project.yml'),
  published_version: 1,
  ...access(true),
} as unknown as Transformation
const INGESTION = {
  id: 'events',
  display_name: 'events',
  source: { ...inShared('ingest/events.py'), kind: 'python' },
  published_version: 1,
  ...access(true),
} as unknown as Ingestion

const REPORT = 'sales/report.ipynb'

/** What shows, as text: "run x", "publish x", "create job". */
function shown(
  path: string,
  { isOwner = false, isPrivate = false, jobs = [] as Job[] | undefined } = {},
): string[] {
  const { targets, publishable, createJob } = fileActions({
    project: 'demo',
    workspace: { id: 'shared', private: isPrivate },
    path,
    transformations: [DBT],
    ingestions: [INGESTION],
    jobs,
    isOwner,
  })
  return [
    ...targets.map(({ displayName }) => `run ${displayName}`),
    ...publishable.map(({ displayName }) => `publish ${displayName}`),
    ...(createJob ? ['create job'] : []),
  ]
}

describe('a file that no target runs', () => {
  test('can become a job, for owners', () => {
    for (const path of ['check.py', REPORT]) {
      expect(shown(path, { isOwner: true })).toEqual(['create job'])
      expect(shown(path)).toEqual([])
    }
  })

  test('has nothing when it is not a Python file or notebook', () => {
    for (const path of ['orders.sql', 'requirements.txt', 'dbt/schema.yml']) {
      expect(shown(path, { isOwner: true })).toEqual([])
    }
  })

  test('can become a job beside the main file of a target', () => {
    const jobs = [job('Daily', inShared(REPORT), true)]

    for (const path of ['sales/dates.py', 'ingest/dates.py', 'dbt/model.py']) {
      expect(shown(path, { isOwner: true, jobs })).toEqual(['create job'])
      expect(shown(path, { jobs })).toEqual([])
    }
  })

  test('has nothing until the jobs are read', () => {
    expect(
      fileActions({
        project: 'demo',
        workspace: { id: 'shared', private: false },
        path: REPORT,
        transformations: [],
        ingestions: [],
        jobs: undefined,
        isOwner: true,
      }).createJob,
    ).toBe(false)
  })
})

describe('a file that a job runs', () => {
  test('is run by every member, and published with use permission', () => {
    const mayPublish = [job('Daily', inShared(REPORT), true)]
    const mayNot = [job('Daily', inShared(REPORT))]

    expect(shown(REPORT, { jobs: mayNot })).toEqual(['run Daily'])
    expect(shown(REPORT, { jobs: mayPublish })).toEqual(['run Daily', 'publish Daily'])
    expect(shown(REPORT, { jobs: mayPublish, isOwner: true })).toEqual([
      'run Daily',
      'publish Daily',
    ])
  })

  test('lets the person pick among several, each with its own permission', () => {
    const jobs = [
      job('Daily', inShared(REPORT)),
      job('Weekly', { ...inShared(''), main: REPORT }, true),
    ]

    expect(shown(REPORT, { jobs })).toEqual(['run Daily', 'run Weekly', 'publish Weekly'])
  })

  test('is not the one of a job with code from Git, or from another workspace', () => {
    const jobs = [
      job('Git', { kind: 'git', url: 'https://example.com/x.git', ref: 'main', main: REPORT }, true),
      job('Other', { ...inShared(REPORT), workspace_id: 'team' }, true),
    ]

    expect(shown(REPORT, { jobs, isOwner: true })).toEqual(['create job'])
  })
})

test('files of ingestions and dbt projects keep Run and Publish', () => {
  // A job that runs the ingestion is not a job of the file.
  const jobs = [{ id: 'nightly', display_name: 'Nightly', script: null } as unknown as Job]

  expect(shown('ingest/events.py', { isOwner: true, jobs })).toEqual([
    'run events',
    'publish events',
  ])
  expect(shown('ingest/events.py', { jobs })).toEqual(['run events'])
  expect(shown('dbt/dbt_project.yml', { jobs })).toEqual(['run mart', 'publish mart'])
})

test('a private workspace has none of these', () => {
  const jobs = [job('Daily', inShared(REPORT), true)]

  for (const path of [REPORT, 'check.py', 'ingest/events.py', 'dbt/dbt_project.yml']) {
    expect(shown(path, { isPrivate: true, isOwner: true, jobs })).toEqual([])
  }
})
