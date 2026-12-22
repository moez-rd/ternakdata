import { describe, expect, test } from 'bun:test'
import type { Ingestion, Run, Transformation } from '@/api/client'
import { attentionItems, workspaceOwners, type WorkspaceTarget } from './attention'

function run(slug: string, status: Run['status'], kind: Run['target']['kind'] = 'ingestion'): Run {
  return { id: crypto.randomUUID(), target: { kind, slug }, status } as unknown as Run
}

function target(slug: string, changes: Partial<NonNullable<WorkspaceTarget['changes']>> | null) {
  return {
    owner: { project: 'demo', family: 'transformations', slug },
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
      { kind: 'ingestion', slug: 'orders', reason: 'Failed 2 times in a row', status: 'failed' },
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
      attentionItems({ ...NOTHING, targets }).map(({ slug, reason }) => [slug, reason]),
    ).toEqual([
      ['broken', 'Packages of version 3 failed to install'],
      ['changed', 'Code changed since version 3'],
      ['new', 'No published version, so it cannot run'],
    ])
  })

  test('puts failures before unpublished code, and leaves out catalogs still being set up', () => {
    const items = attentionItems({
      catalogs: [
        { slug: 'raw', status: 'active' },
        { slug: 'lab', status: 'provisioning' },
        { slug: 'staging', status: 'failed' },
      ],
      runs: [run('orders', 'failed')],
      targets: [target('marts', { changed: ['a.sql'] })],
    })
    expect(items.map((item) => item.slug)).toEqual(['staging', 'orders', 'marts'])
  })
})

test('workspaceOwners finds Python ingestions and transformations with workspace code', () => {
  const transformations = [
    { slug: 'marts', code: { kind: 'workspace' } },
    { slug: 'from_git', code: { kind: 'git' } },
  ] as unknown as Transformation[]
  const ingestions = [
    { slug: 'api', source: { kind: 'python' } },
    { slug: 'orders', source: { kind: 'postgres' } },
  ] as unknown as Ingestion[]
  expect(workspaceOwners('demo', transformations, ingestions)).toEqual([
    { project: 'demo', family: 'ingestions', slug: 'api' },
    { project: 'demo', family: 'transformations', slug: 'marts' },
  ])
})
