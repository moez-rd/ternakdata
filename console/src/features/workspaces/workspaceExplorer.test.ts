import { describe, expect, test } from 'bun:test'
import type { FileType } from '@/api/client'
import {
  createWorkspaceExplorer,
  type ExplorerEffect,
  type ExplorerNode,
  type ListFolderOptions,
  type UploadFile,
  type WorkspaceFolderEntry,
  type WorkspaceStorage,
} from './workspaceExplorer'

const FILE_TYPES: readonly FileType[] = [
  { extension: '.sql', media_type: 'text/sql', editor: 'code', language: 'sql' },
  { extension: '.py', media_type: 'text/x-python', editor: 'code', language: 'python' },
  { extension: '.ipynb', media_type: 'application/json', editor: 'notebook', language: null },
]

interface Deferred<T> {
  promise: Promise<T>
  resolve: (value: T) => void
  reject: (error: unknown) => void
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void
  let reject!: (error: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function makeUploadFile(name: string, bytes: string | Uint8Array, sizeOverride?: number): UploadFile {
  const data = typeof bytes === 'string' ? new TextEncoder().encode(bytes) : bytes
  return {
    name,
    size: sizeOverride ?? data.byteLength,
    arrayBuffer: async () => data.slice().buffer,
  }
}

function createMemoryWorkspaceStorage(initial: Record<string, Record<string, string>>) {
  const stores: Record<string, Map<string, string>> = Object.fromEntries(
    Object.entries(initial).map(([workspace, files]) => [workspace, new Map(Object.entries(files))]),
  )
  const calls = { listFolder: 0, createFile: 0, moveItem: 0, deleteItem: 0 }
  const signals: (AbortSignal | undefined)[] = []
  let listHook:
    | ((workspace: string, folder: string, options?: ListFolderOptions) => Promise<readonly WorkspaceFolderEntry[]> | undefined)
    | null = null
  let createHook: ((workspace: string, path: string, content: string) => Promise<void> | void) | null = null

  function computeListing(workspace: string, folder: string): WorkspaceFolderEntry[] {
    const folders = new Map<string, WorkspaceFolderEntry>()
    const files: WorkspaceFolderEntry[] = []
    for (const filePath of stores[workspace].keys()) {
      if (!filePath.startsWith(folder)) {
        continue
      }
      const rest = filePath.slice(folder.length)
      const slash = rest.indexOf('/')
      if (slash >= 0) {
        const name = `${rest.slice(0, slash)}/`
        const fullPath = `${folder}${name}`
        if (!folders.has(fullPath)) {
          folders.set(fullPath, { name, path: fullPath, folder: true, file_type: null })
        }
      } else {
        const dot = rest.lastIndexOf('.')
        files.push({
          name: rest,
          path: filePath,
          folder: false,
          file_type: dot >= 0 ? rest.slice(dot) : null,
        })
      }
    }
    return [
      ...[...folders.values()].sort((a, b) => a.name.localeCompare(b.name)),
      ...files.sort((a, b) => a.name.localeCompare(b.name)),
    ]
  }

  const storage: WorkspaceStorage = {
    async listFolder(workspace, folder, options) {
      calls.listFolder += 1
      signals.push(options?.signal)
      const overridden = listHook?.(workspace, folder, options)
      if (overridden) {
        return overridden
      }
      return computeListing(workspace, folder)
    },
    async createFile(workspace, path, content) {
      calls.createFile += 1
      await createHook?.(workspace, path, content)
      if (stores[workspace].has(path)) {
        throw new Error(`File '${path}' already exists.`)
      }
      stores[workspace].set(path, content)
      return { path }
    },
    async moveItem(workspace, from, to, folder) {
      calls.moveItem += 1
      const store = stores[workspace]
      if (!folder) {
        const content = store.get(from)
        if (content === undefined) {
          throw new Error(`File '${from}' not found.`)
        }
        store.delete(from)
        store.set(to, content)
        return
      }
      const fromPrefix = `${from}/`
      const toPrefix = `${to}/`
      for (const [path, content] of [...store.entries()]) {
        if (path.startsWith(fromPrefix)) {
          store.delete(path)
          store.set(toPrefix + path.slice(fromPrefix.length), content)
        }
      }
    },
    async deleteItem(workspace, path, folder) {
      calls.deleteItem += 1
      const store = stores[workspace]
      if (!folder) {
        store.delete(path)
        return
      }
      for (const filePath of [...store.keys()]) {
        if (filePath.startsWith(path)) {
          store.delete(filePath)
        }
      }
    },
  }

  return {
    storage,
    calls,
    signals,
    readFile: (workspace: string, path: string) => stores[workspace].get(path),
    filesIn: (workspace: string) => [...stores[workspace].keys()].sort(),
    computeListing,
    setListHook: (hook: typeof listHook) => {
      listHook = hook
    },
    setCreateHook: (hook: typeof createHook) => {
      createHook = hook
    },
  }
}

function findNode(nodes: readonly ExplorerNode[], id: string): ExplorerNode | undefined {
  for (const node of nodes) {
    if (node.id === id) {
      return node
    }
    if (node.kind === 'root' || node.kind === 'folder') {
      const found = findNode(node.children, id)
      if (found) {
        return found
      }
    }
  }
  return undefined
}

describe('workspaceExplorer', () => {
  test('performs zero I/O on construction and loads roots and ancestors on syncOpenFile', async () => {
    const mem = createMemoryWorkspaceStorage({
      shared: { 'models/staging/orders.sql': 'select 1' },
      mine: { 'scratch.sql': 'select 2' },
    })
    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared', 'mine'],
      home: 'shared',
      initialOpenFile: 'shared/models/staging/orders.sql',
    })

    expect(mem.calls.listFolder).toBe(0)

    await explorer.syncOpenFile('shared/models/staging/orders.sql')
    expect(mem.calls.listFolder).toBe(4) // shared/, mine/, shared/models/, shared/models/staging/
    expect(explorer.getSnapshot().expanded.has('shared/models/')).toBe(true)
    expect(explorer.getSnapshot().expanded.has('shared/models/staging/')).toBe(true)
    expect(findNode(explorer.getSnapshot().roots, 'shared/models/staging/orders.sql')).toMatchObject({
      kind: 'file',
      label: 'orders.sql',
      permissions: { canCreate: false, canRename: true, canMove: true, canDelete: true },
    })
    expect(findNode(explorer.getSnapshot().roots, 'shared/')).toMatchObject({
      kind: 'root',
      permissions: { canCreate: true, canRename: false, canMove: false, canDelete: false },
    })
  })

  test('lazy-loads on expand, surfaces errors, and recovers via retryFolder', async () => {
    const mem = createMemoryWorkspaceStorage({
      shared: { 'analytics/kpi.sql': 'select 1' },
    })
    let shouldFail = true
    mem.setListHook((workspace, folder) => {
      if (workspace === 'shared' && folder === 'analytics/' && shouldFail) {
        return Promise.reject(new Error('Network down'))
      }
      return undefined
    })

    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
    })
    await explorer.syncOpenFile(undefined)

    await explorer.setExpanded(new Set(['shared/', 'shared/analytics/']))
    const failed = findNode(explorer.getSnapshot().roots, 'shared/analytics/')
    expect(failed?.kind === 'folder' && failed.status).toEqual({
      kind: 'error',
      error: new Error('Network down'),
    })

    shouldFail = false
    await explorer.retryFolder('shared', 'analytics/')
    const recovered = findNode(explorer.getSnapshot().roots, 'shared/analytics/')
    expect(recovered?.kind === 'folder' && recovered.status).toBe('ready')
    expect(findNode(explorer.getSnapshot().roots, 'shared/analytics/kpi.sql')?.kind).toBe('file')
  })

  test('refreshes without flickering and drops stale out-of-order responses', async () => {
    const mem = createMemoryWorkspaceStorage({
      shared: { 'a.sql': 'select 1' },
    })
    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
    })
    await explorer.syncOpenFile(undefined)

    const slow = deferred<readonly WorkspaceFolderEntry[]>()
    const fast = deferred<readonly WorkspaceFolderEntry[]>()
    let count = 0
    mem.setListHook((workspace, folder) => {
      if (workspace === 'shared' && folder === '') {
        count += 1
        return count === 1 ? slow.promise : fast.promise
      }
      return undefined
    })

    const firstRefresh = explorer.retryFolder('shared', '')
    // Existing entries remain visible with status 'ready' while refreshing.
    const duringRefresh = findNode(explorer.getSnapshot().roots, 'shared/')
    expect(duringRefresh?.kind === 'root' && duringRefresh.status).toBe('ready')
    expect(duringRefresh?.kind === 'root' && duringRefresh.children.length).toBe(1)

    const secondRefresh = explorer.retryFolder('shared', '')
    fast.resolve([{ name: 'fresh.sql', path: 'fresh.sql', folder: false, file_type: '.sql' }])
    await secondRefresh
    slow.resolve([{ name: 'stale.sql', path: 'stale.sql', folder: false, file_type: '.sql' }])
    await firstRefresh

    expect(findNode(explorer.getSnapshot().roots, 'shared/fresh.sql')?.kind).toBe('file')
    expect(findNode(explorer.getSnapshot().roots, 'shared/stale.sql')).toBeUndefined()
  })

  test('dispose aborts in-flight reads and cleanly recovers on StrictMode remount', async () => {
    const mem = createMemoryWorkspaceStorage({
      shared: { 'hello.sql': 'select 1' },
    })
    const firstLoad = deferred<readonly WorkspaceFolderEntry[]>()
    let attempt = 0
    mem.setListHook((workspace, folder) => {
      if (workspace === 'shared' && folder === '') {
        attempt += 1
        return attempt === 1 ? firstLoad.promise : undefined
      }
      return undefined
    })

    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
    })
    const pendingSync = explorer.syncOpenFile(undefined)
    expect(mem.signals[0]?.aborted).toBe(false)

    explorer.dispose()
    expect(mem.signals[0]?.aborted).toBe(true)
    firstLoad.resolve([{ name: 'aborted.sql', path: 'aborted.sql', folder: false, file_type: '.sql' }])
    await pendingSync

    expect(findNode(explorer.getSnapshot().roots, 'shared/aborted.sql')).toBeUndefined()

    // Remount calls syncOpenFile again and succeeds cleanly.
    await explorer.syncOpenFile(undefined)
    expect(findNode(explorer.getSnapshot().roots, 'shared/hello.sql')?.kind).toBe('file')
  })

  test('manages client-only empty folders locally until materialized by a file', async () => {
    const mem = createMemoryWorkspaceStorage({
      shared: { 'existing.sql': 'select 1' },
    })
    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
    })
    await explorer.syncOpenFile(undefined)

    // Create empty folder -> no storage write.
    explorer.startNewFolder('shared', '')
    expect((await explorer.submitInline('scratch')).ok).toBe(true)
    expect(mem.calls.createFile).toBe(0)

    const scratchNode = findNode(explorer.getSnapshot().roots, 'shared/scratch/')
    expect(scratchNode?.kind === 'folder' && scratchNode.emptyLabel).toBe(
      'Empty folder. Save a file here to keep it.',
    )

    // Conflict against existing file and existing draft folder.
    explorer.startNewFolder('shared', '')
    const dup = await explorer.submitInline('scratch')
    expect(dup.ok).toBe(false)
    expect(await explorer.submitInline('existing.sql')).toMatchObject({ ok: false })
    explorer.cancelInline()

    // Rename draft folder locally.
    explorer.startRename({ workspace: 'shared', path: 'scratch/', folder: true })
    expect(await explorer.submitInline('wip')).toMatchObject({
      ok: true,
      notice: { tone: 'info', title: 'Renamed scratch to wip.' },
    })
    expect(mem.calls.moveItem).toBe(0)

    // Move draft folder into nested non-existent destination locally.
    explorer.openMove({ workspace: 'shared', path: 'wip/', folder: true })
    expect(await explorer.submitMove('deep/nested')).toMatchObject({
      ok: true,
      notice: { tone: 'info', title: 'Moved wip to deep/nested/wip.' },
    })
    expect(mem.calls.moveItem).toBe(0)
    expect(findNode(explorer.getSnapshot().roots, 'shared/deep/nested/wip/')?.kind).toBe('folder')

    // Delete dialog exposes semantic impact 'empty-folder' without draftOnly.
    explorer.openDelete({ workspace: 'shared', path: 'deep/nested/wip/', folder: true })
    expect(explorer.getSnapshot().dialog).toMatchObject({ kind: 'delete', impact: 'empty-folder' })
    explorer.closeDialog()

    // Creating a notebook inside materializes it and prunes draft ancestors.
    explorer.startNewFile('.ipynb', 'shared', 'deep/nested/wip/')
    const created = await explorer.submitInline('explore')
    expect(created).toEqual({
      ok: true,
      navigateTo: { kind: 'file', workspace: 'shared', path: 'deep/nested/wip/explore.ipynb' },
    })
    expect(JSON.parse(mem.readFile('shared', 'deep/nested/wip/explore.ipynb')!).nbformat).toBe(4)
    const materialized = findNode(explorer.getSnapshot().roots, 'shared/deep/nested/wip/')
    expect(materialized?.kind === 'folder' && materialized.emptyLabel).toBe('Empty')
  })

  test('rewrites nested draft folders on server folder move and deletes draft folder locally', async () => {
    const mem = createMemoryWorkspaceStorage({
      shared: { 'models/orders.sql': 'select 1' },
    })
    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
      initialOpenFile: 'shared/models/orders.sql',
    })
    await explorer.syncOpenFile('shared/models/orders.sql')

    explorer.startNewFolder('shared', 'models/')
    expect((await explorer.submitInline('empty_sub')).ok).toBe(true)

    explorer.openMove({ workspace: 'shared', path: 'models/', folder: true })
    const moved = await explorer.submitMove('warehouse')
    expect(moved).toEqual({
      ok: true,
      notice: { tone: 'info', title: 'Moved models to warehouse/models.' },
      navigateTo: { kind: 'file', workspace: 'shared', path: 'warehouse/models/orders.sql' },
    })
    expect(findNode(explorer.getSnapshot().roots, 'shared/warehouse/models/empty_sub/')?.kind).toBe(
      'folder',
    )

    explorer.openDelete({ workspace: 'shared', path: 'warehouse/models/empty_sub/', folder: true })
    expect(explorer.getSnapshot().dialog).toMatchObject({ kind: 'delete', impact: 'empty-folder' })
    const deleted = await explorer.confirmDelete()
    expect(deleted).toEqual({
      ok: true,
      notice: { tone: 'info', title: 'Deleted folder warehouse/models/empty_sub/.' },
    })
    expect(mem.calls.deleteItem).toBe(0)
  })

  test('generates untitled names, validates inline errors with errorTick, and blocks double submit', async () => {
    const mem = createMemoryWorkspaceStorage({
      shared: { 'untitled.sql': 'select 1' },
    })
    const createGate = deferred<void>()
    mem.setCreateHook(() => createGate.promise)

    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
    })
    await explorer.syncOpenFile(undefined)

    explorer.startNewFile('.sql', 'shared', '')
    const inlineNode = findNode(explorer.getSnapshot().roots, '__inline_new__')
    expect(inlineNode?.kind === 'inline-new' && inlineNode.inlineEdit.initialValue).toBe(
      'untitled_2.sql',
    )

    // Invalid name keeps inline open and bumps errorTick.
    expect((await explorer.submitInline('bad/name')).ok).toBe(false)
    const err1 = findNode(explorer.getSnapshot().roots, '__inline_new__')
    expect(err1?.kind === 'inline-new' && err1.inlineEdit.errorTick).toBe(1)

    expect((await explorer.submitInline('bad/name')).ok).toBe(false)
    const err2 = findNode(explorer.getSnapshot().roots, '__inline_new__')
    expect(err2?.kind === 'inline-new' && err2.inlineEdit.errorTick).toBe(2)

    // Single-flight double-submit prevention.
    const first = explorer.submitInline('orders')
    const second = await explorer.submitInline('orders')
    expect(second).toEqual({ ok: false })
    expect(mem.calls.createFile).toBe(1)

    createGate.resolve()
    const result = await first
    expect(result).toEqual({
      ok: true,
      navigateTo: { kind: 'file', workspace: 'shared', path: 'orders.sql' },
    })
    expect(explorer.isEditingInline()).toBe(false)
  })

  test('preserves file extension on rename when omitted and cancels on unchanged name', async () => {
    const mem = createMemoryWorkspaceStorage({
      shared: { 'orders.sql': 'select 1' },
    })
    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
    })
    await explorer.syncOpenFile(undefined)

    explorer.startRename({ workspace: 'shared', path: 'orders.sql', folder: false })
    expect(await explorer.submitInline('orders.sql')).toEqual({ ok: true })
    expect(mem.calls.moveItem).toBe(0)

    explorer.startRename({ workspace: 'shared', path: 'orders.sql', folder: false })
    const renamed = await explorer.submitInline('orders_v2')
    expect(renamed).toEqual({
      ok: true,
      notice: { tone: 'info', title: 'Renamed orders.sql to orders_v2.sql.' },
    })
    expect(mem.readFile('shared', 'orders_v2.sql')).toBe('select 1')
  })

  test('validates uploads upfront and refreshes partial batches on mid-batch failure', async () => {
    const mem = createMemoryWorkspaceStorage({ shared: {} })
    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
    })
    await explorer.syncOpenFile(undefined)

    // Unsupported extension -> zero writes.
    explorer.openUpload('shared', '')
    expect(
      (await explorer.submitUpload({
        workspace: 'shared',
        folder: '',
        files: [makeUploadFile('data.csv', 'a,b')],
      })).ok,
    ).toBe(false)
    expect(mem.calls.createFile).toBe(0)

    // A workspace that is gone -> zero writes.
    expect(
      await explorer.submitUpload({
        workspace: 'gone',
        folder: '',
        files: [makeUploadFile('ok.sql', 'select 1')],
      }),
    ).toEqual({ ok: false, error: 'This workspace is gone: pick another.' })
    expect(mem.calls.createFile).toBe(0)

    // Too large -> zero writes.
    expect(
      (await explorer.submitUpload({
        workspace: 'shared',
        folder: '',
        files: [makeUploadFile('big.sql', 'select 1', 11 * 1024 * 1024)],
      })).ok,
    ).toBe(false)
    expect(mem.calls.createFile).toBe(0)

    // Invalid UTF-8 -> zero writes.
    expect(
      (await explorer.submitUpload({
        workspace: 'shared',
        folder: '',
        files: [makeUploadFile('bad.sql', new Uint8Array([0xff, 0xfe]))],
      })).ok,
    ).toBe(false)
    expect(mem.calls.createFile).toBe(0)

    // Partial failure on second file -> keeps dialog open with error and refreshes first file.
    mem.setCreateHook((_scope, path) => {
      if (path.endsWith('b.sql')) {
        throw new Error('Disk full')
      }
    })
    const partial = await explorer.submitUpload({
      workspace: 'shared',
      folder: 'batch',
      files: [makeUploadFile('a.sql', 'select 1'), makeUploadFile('b.sql', 'select 2')],
    })
    expect(partial).toEqual({ ok: false, error: 'Disk full' })
    expect(explorer.getSnapshot().dialog).toMatchObject({
      kind: 'upload',
      pending: false,
      error: new Error('Disk full'),
    })
    expect(findNode(explorer.getSnapshot().roots, 'shared/batch/')?.kind).toBe('folder')

    // Full success after clearing failure.
    mem.setCreateHook(null)
    const ok = await explorer.submitUpload({
      workspace: 'shared',
      folder: 'batch',
      files: [makeUploadFile('c.sql', 'select 3'), makeUploadFile('d.py', 'print(1)')],
    })
    expect(ok).toEqual({
      ok: true,
      notice: { tone: 'info', title: 'Uploaded 2 files.' },
      navigateTo: { kind: 'file', workspace: 'shared', path: 'batch/c.sql' },
    })
    expect(explorer.getSnapshot().dialog).toBeNull()
  })

  test('enforces single holdsUnsaved invariant and race-safe reportUnsaved', async () => {
    const effects: ExplorerEffect[] = []
    const mem = createMemoryWorkspaceStorage({
      shared: { 'models/orders.sql': 'select 1' },
    })
    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
      initialOpenFile: 'shared/models/orders.sql',
      onEffect: (effect) => effects.push(effect),
    })
    await explorer.syncOpenFile('shared/models/orders.sql')

    const folder = { workspace: 'shared', path: 'models/', folder: true }
    explorer.reportUnsaved('shared/models/orders.sql', true)

    // Race safety: stale editor cleanup does not clear the newer unsaved file.
    explorer.reportUnsaved('shared/models/other.sql', false)

    // Rename blocks upfront with error notice.
    const rename = explorer.startRename(folder)
    expect(rename).toEqual({
      ok: false,
      notice: {
        tone: 'error',
        title: 'Save changes first',
        description: 'Save models/orders.sql before renaming.',
      },
    })
    expect(explorer.isEditingInline()).toBe(false)

    // Move opens blocked and updates reactively when reportUnsaved clears.
    explorer.openMove(folder)
    expect(explorer.getSnapshot().dialog).toMatchObject({
      kind: 'move',
      blockedByUnsaved: 'models/orders.sql',
    })
    expect((await explorer.submitMove('archive')).ok).toBe(false)

    explorer.reportUnsaved('shared/models/orders.sql', false)
    expect(explorer.getSnapshot().dialog).toMatchObject({
      kind: 'move',
      blockedByUnsaved: null,
    })

    // Delete proceeds even when unsaved and drops open editor with ignoreBlocker.
    explorer.reportUnsaved('shared/models/orders.sql', true)
    explorer.openDelete(folder)
    expect(explorer.getSnapshot().dialog).toMatchObject({
      kind: 'delete',
      impact: 'folder-contents',
    })
    const del = await explorer.confirmDelete()
    expect(del).toEqual({
      ok: true,
      notice: { tone: 'info', title: 'Deleted folder models/.' },
      navigateTo: { kind: 'index', ignoreBlocker: true },
    })
    expect(effects.at(-1)).toEqual({
      ok: true,
      notice: { tone: 'info', title: 'Deleted folder models/.' },
      navigateTo: { kind: 'index', ignoreBlocker: true },
    })
    expect(mem.filesIn('shared')).toEqual([])
  })

  test('follows the workspaces of the project, keeping the state of those that stay', async () => {
    const mem = createMemoryWorkspaceStorage({
      shared: { 'a.sql': 'select 1' },
      drafts: { 'b.sql': 'select 2' },
    })
    const explorer = createWorkspaceExplorer({
      storage: mem.storage,
      fileTypes: FILE_TYPES,
      workspaces: ['shared'],
      home: 'shared',
    })
    await explorer.syncWorkspaces(['shared'], 'shared')
    expect(mem.calls.listFolder).toBe(0) // Nothing is read before the first syncOpenFile.
    await explorer.syncOpenFile(undefined)
    explorer.startNewFolder('shared', '')
    await explorer.submitInline('kept')

    // Added: open, and read at once; the other is not read again.
    await explorer.syncWorkspaces(['shared', 'drafts'], 'shared')
    expect(mem.calls.listFolder).toBe(2)
    expect(explorer.getSnapshot().roots.map((root) => root.id)).toEqual(['shared/', 'drafts/'])
    expect(explorer.getSnapshot().expanded.has('drafts/')).toBe(true)
    expect(findNode(explorer.getSnapshot().roots, 'drafts/b.sql')?.kind).toBe('file')
    expect(findNode(explorer.getSnapshot().roots, 'shared/kept/')?.kind).toBe('folder')

    // Removed: all that was held of it goes, and new items go home.
    explorer.activate({ workspace: 'drafts', path: 'b.sql', folder: false })
    explorer.openDelete({ workspace: 'drafts', path: 'b.sql', folder: false })
    await explorer.syncWorkspaces(['shared'], 'shared')
    const { roots, expanded, dialog } = explorer.getSnapshot()
    expect(roots.map((root) => root.id)).toEqual(['shared/'])
    expect([...expanded].filter((id) => id.startsWith('drafts/'))).toEqual([])
    expect(dialog).toBeNull()
    expect(findNode(roots, 'shared/kept/')?.kind).toBe('folder')
    explorer.openUpload()
    expect(explorer.getSnapshot().dialog).toMatchObject({ initialWorkspace: 'shared' })
  })
})
