import { describe, expect, test } from 'bun:test'
import type { CodeSource, Transformation } from '../../api/client'
import { codeProblem, newCode, requestOf, settingsProblem, titleOf, valuesOf } from './transformationForm'

const TRANSFORMATION: Transformation = {
  id: 'a911c82a5bd9',
  display_name: 'Shop mart',
  kind: 'python',
  settings: { main: 'jobs/mart.py', reads: ['raw'], writes: [], parameters: [] },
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

  test('into a catalog it read, no longer names that one', () => {
    expect(saved({ catalog: 'raw' }).settings).toMatchObject({ reads: [] })
  })
})

describe('what is missing', () => {
  const workspace = (main: string) => ({ kind: 'workspace', folder: 'shop', main })

  test('the main file of workspace code, one its kind runs', () => {
    expect(codeProblem({ kind: 'python', code: workspace('') })).not.toBeNull()
    expect(codeProblem({ kind: 'python', code: workspace('a.ipynb') })).not.toBeNull()
    expect(codeProblem({ kind: 'python', code: workspace('a.py') })).toBeNull()
    expect(codeProblem({ kind: 'python', code: TRANSFORMATION.code })).toBeNull()
  })

  test('the main file named for code in a repository', () => {
    const { code } = TRANSFORMATION
    expect(settingsProblem({ kind: 'notebook', code, settings: { main: 'a.py' } })).toContain('.ipynb')
    expect(settingsProblem({ kind: 'python', code, settings: { main: 'a.py' } })).toBeNull()
    expect(settingsProblem({ kind: 'dbt', code, settings: { project_dir: '' } })).toBeNull()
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
  expect(titleOf({ kind: 'dbt', code, settings: { project_dir: '' } })).toBe('analytics')
  expect(titleOf({ kind: 'dbt', code, settings: { project_dir: 'dbt/shop' } })).toBe('shop')
  expect(titleOf({ kind: 'dbt', code: workspace, settings: {} })).toBe('shop')
  expect(titleOf({ kind: 'python', code, settings: { main: 'jobs/mart.py' } })).toBe('mart')
  expect(titleOf({ kind: 'python', code, settings: { main: 'main.py' } })).toBe('analytics')
  expect(titleOf({ kind: 'dbt', code: { kind: 'git', url: '' }, settings: {} })).toBe('')
})
