import { describe, expect, test } from 'bun:test'
import type { Ingestion, Job, Run, Transformation } from '@/api/client'
import { attentionItems, workspaceOwners, type WorkspaceTarget } from './attention'

function run(id: string, status: Run['status'], kind: Run['target']['kind'] = 'ingestion'): Run {
  return { id: crypto.randomUUID(), target: { kind, id, display_name: id }, status } as unknown as Run
}

function target(id: string, changes: Partial<NonNullable<WorkspaceTarget['changes']>> | null) {
  return {
    owner: { project: 'demo', family: 'transformations', id },
    name: id,
    changes: changes && {
      version: 3,
      added: [],
      changed: [],
      removed: [],
      location_changed: false,
      environment_failed: false,
      ...changes,
    },
  } satisfies WorkspaceTarget
}

const NOTHING = { catalogs: [], runs: [], targets: [] }

describe('attentionItems', () => {
  test('counts the failures since the last success, the latest runs first', () => {
    const runs = [
      run('orders', 'failed'),
      run('orders', 'failed'),
      run('orders', 'succeeded'),
      run('orders', 'failed'),
    ]
    expect(attentionItems({ ...NOTHING, runs })).toEqual([
      { kind: 'ingestion', id: 'orders', name: 'orders', reason: 'Failed 2 times in a row', status: 'failed' },
    ])
  })

  test('leaves out a target whose last run succeeded', () => {
    const runs = [run('orders', 'succeeded'), run('orders', 'failed')]
    expect(attentionItems({ ...NOTHING, runs })).toEqual([])
  })

  test('looks past active and cancelled runs', () => {
    const runs = [run('orders', 'running'), run('orders', 'cancelled'), run('orders', 'failed')]
    expect(attentionItems({ ...NOTHING, runs }).map((item) => item.reason)).toEqual([
      'The last run failed',
    ])
  })

  test('keeps an ingestion and a transformation of one name apart', () => {
    const runs = [run('orders', 'succeeded'), run('orders', 'failed', 'transformation')]
    expect(attentionItems({ ...NOTHING, runs }).map((item) => item.kind)).toEqual([
      'transformation',
    ])
  })

  test('says what is wrong with published code, and nothing while it is unknown or unchanged', () => {
    const targets = [
      target('changed', { changed: ['main.py'] }),
      target('broken', { environment_failed: true }),
      target('new', { version: null, added: ['main.py'] }),
      target('same', {}),
      target('unknown', null),
    ]
    expect(
      attentionItems({ ...NOTHING, targets }).map(({ id, reason }) => [id, reason]),
    ).toEqual([
      ['broken', 'Packages of version 3 failed to install'],
      ['changed', 'Code changed since version 3'],
      ['new', 'No published version, so it cannot run'],
    ])
  })

  test('links the changed file of a job to its job', () => {
    const job = { ...target('daily', { changed: ['daily.py'] }) }
    const targets = [{ ...job, owner: { ...job.owner, family: 'jobs' as const } }]
    expect(attentionItems({ ...NOTHING, targets })).toMatchObject([{ kind: 'script', id: 'daily' }])
  })

  test('puts failures before unpublished code, and leaves out catalogs still being set up', () => {
    const items = attentionItems({
      catalogs: [
        { sql_name: 'raw', display_name: 'Raw', status: 'active' },
        { sql_name: 'lab', display_name: 'Lab', status: 'provisioning' },
        { sql_name: 'staging', display_name: 'Staging', status: 'failed' },
      ],
      runs: [run('orders', 'failed')],
      targets: [target('marts', { changed: ['a.sql'] })],
    })
    expect(items.map((item) => item.id)).toEqual(['staging', 'orders', 'marts'])
    expect(items[0].name).toBe('Staging')
  })
})

test('workspaceOwners finds Python ingestions, transformations and jobs with workspace code', () => {
  const transformations = [
    { id: 'marts', display_name: 'Marts', code: { kind: 'workspace' } },
    { id: 'from_git', code: { kind: 'git' } },
  ] as unknown as Transformation[]
  const ingestions = [
    { id: 'api', display_name: 'API', source: { kind: 'python' } },
    { id: 'orders', source: { kind: 'postgres' } },
  ] as unknown as Ingestion[]
  const jobs = [
    { id: 'daily', display_name: 'Daily', script: { code: { kind: 'workspace' } } },
    { id: 'git_job', script: { code: { kind: 'git' } } },
    { id: 'load', script: null },
  ] as unknown as Job[]
  expect(workspaceOwners('demo', transformations, ingestions, jobs)).toEqual([
    { owner: { project: 'demo', family: 'ingestions', id: 'api' }, name: 'API' },
    { owner: { project: 'demo', family: 'transformations', id: 'marts' }, name: 'Marts' },
    { owner: { project: 'demo', family: 'jobs', id: 'daily' }, name: 'Daily' },
  ])
})
