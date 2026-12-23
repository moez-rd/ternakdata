import { describe, expect, test } from 'bun:test'
import type { CodeSource, Transformation } from '../../api/client'
import { codeProblem, newCode, requestOf, titleOf, valuesOf } from './transformationForm'

const TRANSFORMATION: Transformation = {
  id: 'a911c82a5bd9',
  display_name: 'Shop mart',
  kind: 'dbt',
  settings: { project_dir: 'dbt/mart' },
  code: { kind: 'git', url: 'https://git.example.com/analytics.git', ref: 'main', username: null },
  code_location: 'https://git.example.com/analytics.git',
  has_code_secret: true,
  catalog: 'lab',
  namespace: 'mart',
  run_as: { id: 'c0ffee123456', name: 'etl', enabled: true },
  published_version: null,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
}

function saved(change: Partial<ReturnType<typeof valuesOf>> = {}) {
  return requestOf({ ...valuesOf(TRANSFORMATION), displayName: 'Shop mart', ...change })
}

describe('a transformation opened and saved', () => {
  test('unchanged, keeps its code, settings, secret, place and account', () => {
    expect(saved()).toEqual({
      display_name: 'Shop mart',
      code: TRANSFORMATION.code,
      code_secret: null,
      settings: TRANSFORMATION.settings,
      catalog: 'lab',
      namespace: 'mart',
      run_as_id: 'c0ffee123456',
    })
  })

  test('replaces or removes its secret', () => {
    expect(saved({ secret: 'new' }).code_secret).toBe('new')
    expect(saved({ removeSecret: true }).code_secret).toBe('')
  })
})

describe('code from a workspace', () => {
  const workspace = (main: string) => ({ kind: 'workspace', folder: 'shop', main })

  test('needs the dbt_project.yml of a project', () => {
    for (const main of ['', 'models/orders.sql', 'old_dbt_project.yml']) {
      expect(codeProblem({ code: workspace(main) })).not.toBeNull()
    }
    expect(codeProblem({ code: workspace('dbt_project.yml') })).toBeNull()
    expect(codeProblem({ code: workspace('mart/dbt_project.yml') })).toBeNull()
    expect(codeProblem({ code: TRANSFORMATION.code })).toBeNull()
  })

  test('takes the project folder from that file', () => {
    const settings = (main: string) => saved({ code: workspace(main) }).settings

    expect(settings('dbt_project.yml')).toEqual({ project_dir: '' })
    expect(settings('teams/mart/dbt_project.yml')).toEqual({ project_dir: 'teams/mart' })
  })
})

test('new code from a workspace starts in the one given', () => {
  const source = (kind: string, property: string) =>
    ({
      kind,
      settings_schema: { type: 'object', properties: { [property]: { type: 'string' } } },
    }) as unknown as CodeSource
  expect(newCode(source('workspace', 'workspace_id'), 'c0ffee123456')).toEqual({
    kind: 'workspace',
    workspace_id: 'c0ffee123456',
  })
  expect(newCode(source('git', 'url'), 'c0ffee123456')).toEqual({ kind: 'git', url: '' })
})

test('a name is suggested from the code', () => {
  const { code } = TRANSFORMATION
  const workspace = { kind: 'workspace', folder: 'dbt/shop', main: 'dbt_project.yml' }
  expect(titleOf({ code, settings: { project_dir: '' } })).toBe('analytics')
  expect(titleOf({ code, settings: { project_dir: 'dbt/shop' } })).toBe('shop')
  expect(titleOf({ code: workspace, settings: {} })).toBe('shop')
  expect(titleOf({ code: { ...workspace, main: 'mart/dbt_project.yml' }, settings: {} })).toBe('mart')
  expect(titleOf({ code: { kind: 'git', url: '' }, settings: {} })).toBe('')
})
