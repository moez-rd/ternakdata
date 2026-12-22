import { describe, expect, test } from 'bun:test'
import {
  baseName,
  checkFolderInput,
  checkNameInput,
  checkOptionalFolderInput,
  emptyNotebookContent,
  foldersOf,
  parentOf,
  parseTreeId,
  sharedWorkspaceId,
  treeId,
  workspaceLabel,
} from './workspacePaths'

describe('checkFolderInput', () => {
  test('normalizes valid relative folder paths with a trailing slash', () => {
    expect(checkFolderInput('models')).toEqual({ folder: 'models/' })
    expect(checkFolderInput('  models/staging/  ')).toEqual({ folder: 'models/staging/' })
  })

  test('rejects empty or root-only input', () => {
    expect('error' in checkFolderInput('')).toBe(true)
    expect('error' in checkFolderInput('   ')).toBe(true)
    expect('error' in checkFolderInput('/')).toBe(true)
  })

  test('rejects leading slashes, backslashes, dot segments, and empty segments', () => {
    expect('error' in checkFolderInput('/models')).toBe(true)
    expect('error' in checkFolderInput('models\\staging')).toBe(true)
    expect('error' in checkFolderInput('.')).toBe(true)
    expect('error' in checkFolderInput('models/../other')).toBe(true)
    expect('error' in checkFolderInput('models//staging')).toBe(true)
  })

  test('rejects single- and double-percent-encoded traversal and separators', () => {
    expect('error' in checkFolderInput('%2e%2e')).toBe(true)
    expect('error' in checkFolderInput('models/%252e%252e/other')).toBe(true)
    expect('error' in checkFolderInput('%2fmodels')).toBe(true)
    expect('error' in checkFolderInput('models%5cother')).toBe(true)
  })

  test('rejects control characters and paths over 1024 UTF-8 bytes', () => {
    expect('error' in checkFolderInput('models\x00a')).toBe(true)
    expect('error' in checkFolderInput('models\x1fa')).toBe(true)
    expect('error' in checkFolderInput('models\x7fa')).toBe(true)
    expect('error' in checkFolderInput('a'.repeat(1025))).toBe(true)
    expect('error' in checkFolderInput('é'.repeat(513))).toBe(true)
    expect(checkFolderInput('a'.repeat(1024))).toEqual({ folder: `${'a'.repeat(1024)}/` })
  })
})

describe('checkOptionalFolderInput', () => {
  test('maps empty or root slash to empty string and delegates non-empty paths', () => {
    expect(checkOptionalFolderInput('')).toEqual({ folder: '' })
    expect(checkOptionalFolderInput('  /  ')).toEqual({ folder: '' })
    expect(checkOptionalFolderInput('analytics/raw')).toEqual({ folder: 'analytics/raw/' })
    expect('error' in checkOptionalFolderInput('../escape')).toBe(true)
  })
})

describe('checkNameInput', () => {
  test('trims valid single-segment names', () => {
    expect(checkNameInput('  orders.sql  ')).toEqual({ name: 'orders.sql' })
  })

  test('rejects empty names, slashes, dot segments, encoded slashes, and control characters', () => {
    expect('error' in checkNameInput('   ')).toBe(true)
    expect('error' in checkNameInput('a/b.sql')).toBe(true)
    expect('error' in checkNameInput('a\\b.sql')).toBe(true)
    expect('error' in checkNameInput('a%2fb.sql')).toBe(true)
    expect('error' in checkNameInput('a%255cb.sql')).toBe(true)
    expect('error' in checkNameInput('.')).toBe(true)
    expect('error' in checkNameInput('..')).toBe(true)
    expect('error' in checkNameInput('bad\nname.sql')).toBe(true)
  })
})

describe('tree id and path helpers', () => {
  test('round-trips tree ids of workspaces, folders, and files', () => {
    const workspace = 'c0ffee123456'
    expect(treeId(workspace)).toBe('c0ffee123456/')
    expect(parseTreeId('c0ffee123456/')).toEqual({ workspace, path: '', folder: true })
    expect(parseTreeId('c0ffee123456/models/')).toEqual({ workspace, path: 'models/', folder: true })
    expect(parseTreeId('c0ffee123456/models/a.sql')).toEqual({
      workspace,
      path: 'models/a.sql',
      folder: false,
    })
    expect(parseTreeId('c0ffee123456')).toBeNull()
    expect(parseTreeId('/a.sql')).toBeNull()
  })

  test("names the member's built-in workspace after them, and finds the project's", () => {
    const mine = { id: 'a', display_name: 'Mine', private: true, builtin: true }
    const drafts = { id: 'b', display_name: 'Drafts', private: true, builtin: false }
    const finance = { id: 'c', display_name: 'Finance', private: false, builtin: false }
    const shared = { id: 'd', display_name: 'Shared', private: false, builtin: true }
    const all = [mine, drafts, finance, shared]
    const me = { email: 'max@example.com', username: 'max' }
    expect(all.map((workspace) => workspaceLabel(workspace, me))).toEqual([
      'max@example.com (Me)',
      'Drafts',
      'Finance',
      'Shared',
    ])
    expect(sharedWorkspaceId(all)).toBe('d')
  })

  test('computes parentOf, baseName, and foldersOf', () => {
    expect(parentOf('a/b/c.sql')).toBe('a/b/')
    expect(parentOf('a/b/')).toBe('a/')
    expect(parentOf('a.sql')).toBe('')
    expect(baseName('a/b/c.sql')).toBe('c.sql')
    expect(baseName('a/b/')).toBe('b')
    expect(foldersOf('shared/a/b/c.sql')).toEqual(['shared/', 'shared/a/', 'shared/a/b/'])
  })

  test('creates a valid empty nbformat 4.5 notebook with one code cell', () => {
    const parsed = JSON.parse(emptyNotebookContent()) as {
      nbformat: number
      nbformat_minor: number
      cells: { cell_type: string; id: string; source: string; outputs: unknown[]; execution_count: unknown }[]
    }
    expect(parsed.nbformat).toBe(4)
    expect(parsed.nbformat_minor).toBe(5)
    expect(parsed.cells).toHaveLength(1)
    expect(parsed.cells[0].cell_type).toBe('code')
    expect(parsed.cells[0].id).toMatch(/^[0-9a-f]{8}$/)
    expect(parsed.cells[0].source).toBe('')
    expect(parsed.cells[0].outputs).toEqual([])
    expect(parsed.cells[0].execution_count).toBeNull()
  })
})
