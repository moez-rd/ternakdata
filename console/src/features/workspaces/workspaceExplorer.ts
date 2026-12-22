import type { FileType } from '@/api/client'
import {
  baseName,
  checkNameInput,
  checkOptionalFolderInput,
  emptyNotebookContent,
  foldersOf,
  parentOf,
  parseTreeId,
  treeId,
  type WorkspaceItem,
} from './workspacePaths'
import { formatBytes } from '../../lib/format'

// Client guard before reading a file into memory; the control plane enforces WORKSPACE_MAX_FILE_SIZE.
const CLIENT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024

export interface WorkspaceFolderEntry {
  readonly name: string
  readonly path: string
  readonly folder: boolean
  readonly file_type: string | null
}

export interface ListFolderOptions {
  readonly force?: boolean
  readonly signal?: AbortSignal
}

/** Persistence-only seam for Workspace folders and files; `workspace` is a workspace's id. */
export interface WorkspaceStorage {
  listFolder(
    workspace: string,
    folder: string,
    options?: ListFolderOptions,
  ): Promise<readonly WorkspaceFolderEntry[]>
  createFile(workspace: string, path: string, content: string): Promise<{ readonly path: string }>
  moveItem(workspace: string, from: string, to: string, folder: boolean): Promise<void>
  deleteItem(workspace: string, path: string, folder: boolean): Promise<void>
}

export type ExplorerNavigation =
  | { readonly kind: 'file'; readonly workspace: string; readonly path: string }
  | { readonly kind: 'index'; readonly ignoreBlocker: true }

export interface ExplorerNotice {
  readonly tone: 'info' | 'error'
  readonly title: string
  readonly description?: string
}

export interface ExplorerEffect {
  readonly navigateTo?: ExplorerNavigation
  readonly notice?: ExplorerNotice
}

export type ActionOutcome =
  | ({ readonly ok: true } & ExplorerEffect)
  | ({ readonly ok: false; readonly error?: string } & ExplorerEffect)

/** Structural subset of browser/Bun `File` so tests need no DOM library. */
export interface UploadFile {
  readonly name: string
  readonly size: number
  arrayBuffer(): Promise<ArrayBuffer>
}

export interface UploadRequest {
  readonly workspace: string
  readonly folder: string
  readonly files: readonly UploadFile[]
}

export type ExplorerFolderStatus =
  | 'idle'
  | 'loading'
  | 'ready'
  | { readonly kind: 'error'; readonly error: Error }

export interface ExplorerPermissions {
  readonly canCreate: boolean
  readonly canRename: boolean
  readonly canMove: boolean
  readonly canDelete: boolean
}

export interface ExplorerInlineEdit {
  readonly initialValue: string
  readonly selectEnd: number
  readonly ariaLabel: string
  readonly error: string | null
  readonly errorTick: number
  readonly submitting: boolean
}

export type ExplorerNode =
  | {
      readonly kind: 'root'
      readonly id: string
      readonly workspace: string
      readonly status: ExplorerFolderStatus
      readonly emptyLabel: string
      readonly children: readonly ExplorerNode[]
      readonly permissions: ExplorerPermissions
    }
  | {
      readonly kind: 'folder'
      readonly id: string
      readonly item: WorkspaceItem & { readonly folder: true }
      readonly label: string
      readonly status: ExplorerFolderStatus
      readonly emptyLabel: string
      readonly children: readonly ExplorerNode[]
      readonly permissions: ExplorerPermissions
      readonly inlineEdit?: ExplorerInlineEdit
    }
  | {
      readonly kind: 'file'
      readonly id: string
      readonly item: WorkspaceItem & { readonly folder: false }
      readonly label: string
      readonly fileType: string | null
      readonly permissions: ExplorerPermissions
      readonly inlineEdit?: ExplorerInlineEdit
    }
  | {
      readonly kind: 'inline-new'
      readonly id: '__inline_new__'
      readonly target: 'file' | 'folder'
      readonly extension?: string
      readonly label: string
      readonly permissions: ExplorerPermissions
      readonly inlineEdit: ExplorerInlineEdit
    }

export type ExplorerDialog =
  | {
      readonly kind: 'upload'
      readonly initialWorkspace: string
      readonly initialFolder: string
      readonly pending: boolean
      readonly error: Error | null
    }
  | {
      readonly kind: 'move'
      readonly item: WorkspaceItem
      readonly from: string
      readonly name: string
      readonly initialDestination: string
      readonly blockedByUnsaved: string | null
      readonly pending: boolean
      readonly error: Error | null
    }
  | {
      readonly kind: 'delete'
      readonly item: WorkspaceItem
      readonly impact: 'empty-folder' | 'folder-contents' | 'file'
      readonly pending: boolean
      readonly error: Error | null
    }

export interface WorkspaceExplorerSnapshot {
  readonly roots: readonly ExplorerNode[]
  readonly expanded: ReadonlySet<string>
  readonly openFile: string | undefined
  readonly dialog: ExplorerDialog | null
  readonly explorerOpenSignal: number
}

export interface WorkspaceExplorerConfig {
  readonly storage: WorkspaceStorage
  readonly fileTypes: readonly FileType[]
  /** The ids of the workspaces shown, in the tree's order. */
  readonly workspaces: readonly string[]
  /** The one of them that takes new items while nothing is picked. */
  readonly home: string
  readonly initialOpenFile?: string
  readonly onEffect?: (effect: ExplorerEffect) => void
}

export interface WorkspaceExplorer {
  readonly fileTypes: readonly FileType[]

  subscribe(listener: () => void): () => void
  getSnapshot(): WorkspaceExplorerSnapshot
  isEditingInline(): boolean
  whenIdle(): Promise<void>
  dispose(): void

  /** Shows these workspaces from now on, keeping the state of those that stay. */
  syncWorkspaces(workspaces: readonly string[], home: string): Promise<void>
  syncOpenFile(openFile: string | undefined): Promise<void>
  setExpanded(next: ReadonlySet<string>): Promise<void>
  activate(item: WorkspaceItem): ActionOutcome
  retryFolder(workspace: string, folder: string): Promise<void>
  reportUnsaved(fileId: string, unsaved: boolean): void

  startNewFile(extension: string, workspace?: string, folder?: string): void
  startNewFolder(workspace?: string, folder?: string): void
  startRename(item: WorkspaceItem): ActionOutcome
  submitInline(rawValue: string): Promise<ActionOutcome>
  cancelInline(): void

  openUpload(workspace?: string, folder?: string): void
  openMove(item: WorkspaceItem): void
  openDelete(item: WorkspaceItem): void
  closeDialog(): void
  submitUpload(request: UploadRequest): Promise<ActionOutcome>
  submitMove(destination: string): Promise<ActionOutcome>
  confirmDelete(): Promise<ActionOutcome>
  clearError(): void
}

type InlineActionState =
  | { kind: 'new-file'; workspace: string; folder: string; extension: string; initialName: string }
  | { kind: 'new-folder'; workspace: string; folder: string; initialName: string }
  | { kind: 'rename'; item: WorkspaceItem }

type InternalDialog =
  | { kind: 'upload'; initialWorkspace: string; initialFolder: string; pending: boolean; error: Error | null }
  | { kind: 'move'; item: WorkspaceItem; pending: boolean; error: Error | null }
  | { kind: 'delete'; item: WorkspaceItem; pending: boolean; error: Error | null }

interface FolderRecord {
  status: ExplorerFolderStatus
  entries: readonly WorkspaceFolderEntry[] | undefined
  epoch: number
  controller: AbortController | null
}

const ROOT_PERMISSIONS: ExplorerPermissions = {
  canCreate: true,
  canRename: false,
  canMove: false,
  canDelete: false,
}

const FOLDER_PERMISSIONS: ExplorerPermissions = {
  canCreate: true,
  canRename: true,
  canMove: true,
  canDelete: true,
}

const FILE_PERMISSIONS: ExplorerPermissions = {
  canCreate: false,
  canRename: true,
  canMove: true,
  canDelete: true,
}

const INLINE_NEW_PERMISSIONS: ExplorerPermissions = {
  canCreate: false,
  canRename: false,
  canMove: false,
  canDelete: false,
}

function toError(error: unknown, fallback = 'Operation failed.'): Error {
  if (error instanceof Error) {
    return error
  }
  return new Error(typeof error === 'string' ? error : fallback)
}

function nextUntitledName(taken: Set<string>, stem: string, extension = ''): string {
  const first = `${stem}${extension}`
  if (!taken.has(first)) {
    return first
  }
  for (let index = 2; ; index++) {
    const candidate = `${stem}_${index}${extension}`
    if (!taken.has(candidate)) {
      return candidate
    }
  }
}

/**
 * Framework-agnostic state machine for the Workspace explorer: owns folder loading,
 * client-only empty folders, inline create/rename, move/delete/upload dialogs, conflict
 * detection, and the single unsaved-file guard.
 */
export function createWorkspaceExplorer(config: WorkspaceExplorerConfig): WorkspaceExplorer {
  const { storage, fileTypes } = config
  const extensions = fileTypes.map((type) => type.extension)

  const listeners = new Set<() => void>()
  const pendingOps = new Set<Promise<unknown>>()
  const listings = new Map<string, FolderRecord>()
  const read = new Set<string>()
  const draftFolders = new Set<string>()

  let workspaces = config.workspaces
  let home = config.home
  let initialized = false
  let openFile: string | undefined = config.initialOpenFile
  let current: WorkspaceItem | null = openFile ? parseTreeId(openFile) : null
  let expanded = new Set<string>()
  for (const workspace of workspaces) {
    expanded.add(treeId(workspace))
  }
  if (openFile) {
    for (const ancestor of foldersOf(openFile)) {
      expanded.add(ancestor)
    }
  }

  let inlineAction: InlineActionState | null = null
  let inlineError: { message: string; tick: number } | null = null
  let inlineSubmitting = false
  let dialog: InternalDialog | null = null
  let unsavedFile: string | undefined
  let explorerOpenSignal = 0

  function hasWorkspace(workspace: string): boolean {
    return workspaces.includes(workspace)
  }

  function track<T>(promise: Promise<T>): Promise<T> {
    pendingOps.add(promise)
    promise.then(
      () => {
        pendingOps.delete(promise)
      },
      () => {
        pendingOps.delete(promise)
      },
    )
    return promise
  }

  function emitEffect(effect: ExplorerEffect) {
    if (effect.navigateTo || effect.notice) {
      config.onEffect?.(effect)
    }
  }

  function finish(outcome: ActionOutcome): ActionOutcome {
    emitEffect(outcome)
    return outcome
  }

  function isServerFolder(workspace: string, folderPath: string): boolean {
    if (folderPath === '') {
      return true
    }
    const parentId = treeId(workspace, parentOf(folderPath))
    const parentRecord = listings.get(parentId)
    return (
      parentRecord?.entries?.some((entry) => entry.folder && entry.path === folderPath) ?? false
    )
  }

  function isDraftOnly(workspace: string, folderPath: string): boolean {
    return (
      folderPath !== '' &&
      draftFolders.has(treeId(workspace, folderPath)) &&
      !isServerFolder(workspace, folderPath)
    )
  }

  function holdsUnsaved(item: WorkspaceItem): boolean {
    if (unsavedFile === undefined) {
      return false
    }
    const itemId = treeId(item.workspace, item.path)
    return item.folder ? unsavedFile.startsWith(itemId) : unsavedFile === itemId
  }

  /** The path of the unsaved file, for a message. */
  function unsavedPath(): string {
    return (unsavedFile && parseTreeId(unsavedFile)?.path) || ''
  }

  function defaultTarget(): { workspace: string; folder: string } {
    if (current && hasWorkspace(current.workspace)) {
      return {
        workspace: current.workspace,
        folder: current.folder ? current.path : parentOf(current.path),
      }
    }
    return { workspace: home, folder: '' }
  }

  function resolveFolderTarget(
    workspace?: string,
    folder?: string,
  ): { workspace: string; folder: string } | null {
    const fallback = defaultTarget()
    const targetWorkspace = workspace ?? fallback.workspace
    if (!hasWorkspace(targetWorkspace)) {
      return null
    }
    return { workspace: targetWorkspace, folder: folder ?? fallback.folder }
  }

  function takenNamesIn(workspace: string, folder: string): Set<string> {
    const taken = new Set<string>()
    const parentId = treeId(workspace, folder)
    const record = listings.get(parentId)
    for (const entry of record?.entries ?? []) {
      taken.add(entry.folder ? entry.name.replace(/\/$/, '') : entry.name)
    }
    for (const draftId of draftFolders) {
      const parsed = parseTreeId(draftId)
      if (!parsed || parsed.workspace !== workspace || parsed.path === '') {
        continue
      }
      if (parentOf(draftId) === parentId) {
        taken.add(parsed.path.slice(folder.length).replace(/\/$/, ''))
      }
    }
    return taken
  }

  function checkLocalFolderConflict(workspace: string, folderPath: string): string | null {
    const folderId = treeId(workspace, folderPath)
    if (draftFolders.has(folderId)) {
      return `Folder '${folderPath}' already exists.`
    }
    const targetNoSlash = folderPath.slice(0, -1)
    for (const [readId, record] of listings.entries()) {
      const parsed = parseTreeId(readId)
      if (!parsed || parsed.workspace !== workspace || !record.entries) {
        continue
      }
      for (const entry of record.entries) {
        if (entry.folder && entry.path === folderPath) {
          return `Folder '${folderPath}' already exists.`
        }
        if (!entry.folder) {
          if (entry.path === targetNoSlash) {
            return `'${entry.path}' is a file.`
          }
          if (folderPath.startsWith(`${entry.path}/`)) {
            return `'${entry.path}' is a file, so it cannot hold '${folderPath}'.`
          }
        }
      }
    }
    return null
  }

  function inlineEditForRename(item: WorkspaceItem): ExplorerInlineEdit | undefined {
    if (
      inlineAction?.kind !== 'rename' ||
      treeId(inlineAction.item.workspace, inlineAction.item.path) !== treeId(item.workspace, item.path)
    ) {
      return undefined
    }
    const currentName = baseName(item.path)
    const dot = item.folder ? -1 : currentName.lastIndexOf('.')
    const selectEnd = dot > 0 ? dot : currentName.length
    return {
      initialValue: currentName,
      selectEnd,
      ariaLabel: item.folder ? 'Rename folder' : 'Rename file',
      error: inlineError?.message ?? null,
      errorTick: inlineError?.tick ?? 0,
      submitting: inlineSubmitting,
    }
  }

  function inlineNewNodeFor(
    workspace: string,
    folderPath: string,
  ): { kind: 'new-file' | 'new-folder'; node: ExplorerNode } | null {
    if (
      !inlineAction ||
      (inlineAction.kind !== 'new-file' && inlineAction.kind !== 'new-folder') ||
      inlineAction.workspace !== workspace ||
      inlineAction.folder !== folderPath
    ) {
      return null
    }
    const extension = inlineAction.kind === 'new-file' ? inlineAction.extension : undefined
    const selectEnd =
      extension === undefined
        ? inlineAction.initialName.length
        : Math.max(0, inlineAction.initialName.length - extension.length)
    return {
      kind: inlineAction.kind,
      node: {
        kind: 'inline-new',
        id: '__inline_new__',
        target: extension === undefined ? 'folder' : 'file',
        extension,
        label: inlineAction.initialName,
        permissions: INLINE_NEW_PERMISSIONS,
        inlineEdit: {
          initialValue: inlineAction.initialName,
          selectEnd,
          ariaLabel: extension === undefined ? 'New folder name' : 'New file name',
          error: inlineError?.message ?? null,
          errorTick: inlineError?.tick ?? 0,
          submitting: inlineSubmitting,
        },
      },
    }
  }

  function draftChildrenOf(
    workspace: string,
    folderPath: string,
    serverFolderPaths: Set<string>,
  ): ExplorerNode[] {
    const parentId = treeId(workspace, folderPath)
    const items: { path: string; name: string }[] = []
    for (const draftId of draftFolders) {
      const parsed = parseTreeId(draftId)
      if (
        !parsed ||
        parsed.workspace !== workspace ||
        parsed.path === '' ||
        serverFolderPaths.has(parsed.path)
      ) {
        continue
      }
      if (parentOf(draftId) === parentId) {
        items.push({ path: parsed.path, name: parsed.path.slice(folderPath.length).replace(/\/$/, '') })
      }
    }
    items.sort((a, b) => a.name.localeCompare(b.name))
    return items.map((entry) => projectFolder(workspace, entry.path, entry.name))
  }

  function projectFolderContents(
    workspace: string,
    folderPath: string,
  ): { status: ExplorerFolderStatus; emptyLabel: string; children: ExplorerNode[] } {
    const inlineNew = inlineNewNodeFor(workspace, folderPath)
    if (isDraftOnly(workspace, folderPath)) {
      const drafts = draftChildrenOf(workspace, folderPath, new Set())
      return {
        status: 'ready',
        emptyLabel: 'Empty folder. Save a file here to keep it.',
        children: [
          ...(inlineNew?.kind === 'new-folder' ? [inlineNew.node] : []),
          ...drafts,
          ...(inlineNew?.kind === 'new-file' ? [inlineNew.node] : []),
        ],
      }
    }

    const record = listings.get(treeId(workspace, folderPath))
    if (!record) {
      return {
        status: 'idle',
        emptyLabel: 'Empty',
        children: inlineNew ? [inlineNew.node] : [],
      }
    }
    if (record.entries === undefined) {
      return {
        status: record.status,
        emptyLabel: 'Empty',
        children: inlineNew ? [inlineNew.node] : [],
      }
    }

    const serverFolderPaths = new Set(
      record.entries.filter((entry) => entry.folder).map((entry) => entry.path),
    )
    const drafts = draftChildrenOf(workspace, folderPath, serverFolderPaths)
    const serverFolders = record.entries
      .filter((entry) => entry.folder)
      .map((entry) => projectFolder(workspace, entry.path, entry.name.replace(/\/$/, '')))
    const combinedFolders = [...serverFolders, ...drafts].sort((a, b) => {
      const labelA = a.kind === 'folder' ? a.label : ''
      const labelB = b.kind === 'folder' ? b.label : ''
      return labelA.localeCompare(labelB)
    })
    const files: ExplorerNode[] = record.entries
      .filter((entry) => !entry.folder)
      .map((entry) => {
        const item: WorkspaceItem & { folder: false } = { workspace, path: entry.path, folder: false }
        return {
          kind: 'file',
          id: treeId(workspace, entry.path),
          item,
          label: entry.name,
          fileType: entry.file_type,
          permissions: FILE_PERMISSIONS,
          inlineEdit: inlineEditForRename(item),
        }
      })

    return {
      status: record.status,
      emptyLabel: 'Empty',
      children: [
        ...(inlineNew?.kind === 'new-folder' ? [inlineNew.node] : []),
        ...combinedFolders,
        ...(inlineNew?.kind === 'new-file' ? [inlineNew.node] : []),
        ...files,
      ],
    }
  }

  function projectFolder(workspace: string, folderPath: string, label: string): ExplorerNode {
    const item: WorkspaceItem & { folder: true } = { workspace, path: folderPath, folder: true }
    return {
      kind: 'folder',
      id: treeId(workspace, folderPath),
      item,
      label,
      permissions: FOLDER_PERMISSIONS,
      inlineEdit: inlineEditForRename(item),
      ...projectFolderContents(workspace, folderPath),
    }
  }

  function projectDialog(): ExplorerDialog | null {
    if (!dialog) {
      return null
    }
    if (dialog.kind === 'upload') {
      return {
        kind: 'upload',
        initialWorkspace: dialog.initialWorkspace,
        initialFolder: dialog.initialFolder,
        pending: dialog.pending,
        error: dialog.error,
      }
    }
    if (dialog.kind === 'move') {
      return {
        kind: 'move',
        item: dialog.item,
        from: dialog.item.path.replace(/\/$/, ''),
        name: baseName(dialog.item.path),
        initialDestination: parentOf(dialog.item.path).replace(/\/$/, ''),
        blockedByUnsaved: holdsUnsaved(dialog.item) ? unsavedPath() : null,
        pending: dialog.pending,
        error: dialog.error,
      }
    }
    const impact = dialog.item.folder
      ? isDraftOnly(dialog.item.workspace, dialog.item.path)
        ? 'empty-folder'
        : 'folder-contents'
      : 'file'
    return {
      kind: 'delete',
      item: dialog.item,
      impact,
      pending: dialog.pending,
      error: dialog.error,
    }
  }

  function buildSnapshot(): WorkspaceExplorerSnapshot {
    const roots: ExplorerNode[] = workspaces.map((workspace) => ({
      kind: 'root',
      id: treeId(workspace),
      workspace,
      permissions: ROOT_PERMISSIONS,
      ...projectFolderContents(workspace, ''),
    }))
    return {
      roots,
      expanded,
      openFile,
      dialog: projectDialog(),
      explorerOpenSignal,
    }
  }

  let snapshot = buildSnapshot()

  function emit() {
    snapshot = buildSnapshot()
    for (const listener of listeners) {
      listener()
    }
  }

  function setInlineErrorMessage(message: string) {
    inlineError = { message, tick: (inlineError?.tick ?? 0) + 1 }
    emit()
  }

  function clearInlineState(notify = true) {
    inlineAction = null
    inlineError = null
    if (notify) {
      emit()
    }
  }

  function loadFolder(
    workspace: string,
    folderPath: string,
    options?: { force?: boolean },
  ): Promise<void> {
    if (!hasWorkspace(workspace) || isDraftOnly(workspace, folderPath)) {
      return Promise.resolve()
    }
    const id = treeId(workspace, folderPath)
    read.add(id)
    const existing = listings.get(id)
    if (!options?.force && existing) {
      if (existing.status === 'loading' || existing.status === 'ready') {
        return Promise.resolve()
      }
    }

    existing?.controller?.abort()
    const epoch = (existing?.epoch ?? 0) + 1
    const controller = new AbortController()
    const hasEntries = existing?.entries !== undefined
    listings.set(id, {
      status: hasEntries ? 'ready' : 'loading',
      entries: existing?.entries,
      epoch,
      controller,
    })
    if (!hasEntries) {
      emit()
    }

    const promise = storage
      .listFolder(workspace, folderPath, { force: options?.force, signal: controller.signal })
      .then(
        (entries) => {
          const latest = listings.get(id)
          if (!latest || latest.epoch !== epoch || controller.signal.aborted) {
            return
          }
          latest.status = 'ready'
          latest.entries = entries
          latest.controller = null
          emit()
        },
        (error: unknown) => {
          const latest = listings.get(id)
          if (!latest || latest.epoch !== epoch || controller.signal.aborted) {
            return
          }
          latest.status = { kind: 'error', error: toError(error, 'Could not load folder.') }
          latest.entries = undefined
          latest.controller = null
          emit()
        },
      )

    return track(promise)
  }

  function loadReadableIds(ids: Iterable<string>): Promise<void[]> {
    const tasks: Promise<void>[] = []
    for (const id of ids) {
      const parsed = parseTreeId(id)
      if (!parsed || !hasWorkspace(parsed.workspace) || isDraftOnly(parsed.workspace, parsed.path)) {
        continue
      }
      tasks.push(loadFolder(parsed.workspace, parsed.path))
    }
    return Promise.all(tasks)
  }

  async function refreshWorkspace(workspace: string): Promise<void> {
    const tasks: Promise<void>[] = []
    for (const id of read) {
      const parsed = parseTreeId(id)
      if (!parsed || parsed.workspace !== workspace || isDraftOnly(workspace, parsed.path)) {
        continue
      }
      tasks.push(loadFolder(workspace, parsed.path, { force: true }))
    }
    await Promise.allSettled(tasks)
  }

  function addExpanded(ids: Iterable<string>) {
    let changed = false
    const next = new Set(expanded)
    for (const id of ids) {
      if (!next.has(id)) {
        next.add(id)
        changed = true
      }
    }
    if (changed) {
      expanded = next
    }
  }

  /** Drops all that is held of a workspace that is gone. */
  function forgetWorkspace(workspace: string) {
    const top = treeId(workspace)
    for (const id of [...draftFolders]) {
      if (id.startsWith(top)) {
        draftFolders.delete(id)
      }
    }
    for (const id of [...read]) {
      if (id.startsWith(top)) {
        read.delete(id)
        listings.get(id)?.controller?.abort()
        listings.delete(id)
      }
    }
    expanded = new Set([...expanded].filter((id) => !id.startsWith(top)))
    if (unsavedFile?.startsWith(top)) {
      unsavedFile = undefined
    }
    if (current?.workspace === workspace) {
      current = null
    }
    const editedIn =
      inlineAction?.kind === 'rename' ? inlineAction.item.workspace : inlineAction?.workspace
    if (editedIn === workspace) {
      clearInlineState(false)
    }
    const askedOf = dialog?.kind === 'upload' ? dialog.initialWorkspace : dialog?.item.workspace
    if (askedOf === workspace) {
      dialog = null
    }
  }

  function pruneDraftAncestors(workspace: string, paths: readonly string[]) {
    for (const path of paths) {
      for (const ancestor of foldersOf(treeId(workspace, path))) {
        draftFolders.delete(ancestor)
      }
    }
  }

  function rewriteMovedState(item: WorkspaceItem, to: string, draftOnly: boolean): ExplorerNavigation | undefined {
    const nextPath = item.folder ? `${to.replace(/\/$/, '')}/` : to
    const fromId = treeId(item.workspace, item.path)
    const toId = treeId(item.workspace, nextPath)

    if (item.folder) {
      const nextDrafts = new Set<string>()
      for (const id of draftFolders) {
        if (id.startsWith(fromId)) {
          nextDrafts.add(toId + id.slice(fromId.length))
        } else {
          nextDrafts.add(id)
        }
      }
      if (draftOnly) {
        const prefix = `${item.workspace}/`
        for (const ancestor of foldersOf(toId)) {
          if (ancestor !== prefix && !isServerFolder(item.workspace, ancestor.slice(prefix.length))) {
            nextDrafts.add(ancestor)
          }
        }
        nextDrafts.add(toId)
      }
      draftFolders.clear()
      for (const id of nextDrafts) {
        draftFolders.add(id)
      }

      if (!draftOnly) {
        for (const id of [...read]) {
          if (id.startsWith(fromId)) {
            read.delete(id)
            listings.get(id)?.controller?.abort()
            listings.delete(id)
          }
        }
      }
    }

    const nextExpanded = new Set(expanded)
    for (const ancestor of foldersOf(toId)) {
      nextExpanded.add(ancestor)
    }
    if (item.folder && nextExpanded.has(fromId)) {
      nextExpanded.delete(fromId)
      nextExpanded.add(toId)
    }
    expanded = nextExpanded
    current = { workspace: item.workspace, path: nextPath, folder: item.folder }

    const parsedOpen = openFile ? parseTreeId(openFile) : null
    if (parsedOpen && !parsedOpen.folder && parsedOpen.workspace === item.workspace) {
      const holds = item.folder
        ? parsedOpen.path.startsWith(item.path)
        : parsedOpen.path === item.path
      if (holds) {
        const updatedPath = item.folder
          ? nextPath + parsedOpen.path.slice(item.path.length)
          : nextPath
        return { kind: 'file', workspace: item.workspace, path: updatedPath }
      }
    }
    return undefined
  }

  function revealCreatedFiles(workspace: string, paths: readonly string[]): ExplorerNavigation | undefined {
    if (paths.length === 0) {
      return undefined
    }
    pruneDraftAncestors(workspace, paths)
    const first = paths[0]
    const firstId = treeId(workspace, first)
    const ancestors = foldersOf(firstId)
    addExpanded(ancestors)
    void loadReadableIds(ancestors)
    current = { workspace, path: first, folder: false }
    return { kind: 'file', workspace, path: first }
  }

  function openInline(action: InlineActionState, targetId: string, revealSelf: boolean) {
    const ids = revealSelf ? [...foldersOf(targetId), targetId] : foldersOf(targetId)
    addExpanded(ids)
    explorerOpenSignal += 1
    inlineAction = action
    inlineError = null
    if (dialog && !dialog.pending) {
      dialog = null
    }
    emit()
    void loadReadableIds(ids)
  }

  return {
    fileTypes,

    subscribe(listener) {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },

    getSnapshot() {
      return snapshot
    },

    isEditingInline() {
      return inlineAction !== null
    },

    async whenIdle() {
      while (pendingOps.size > 0) {
        await Promise.allSettled([...pendingOps])
      }
    },

    dispose() {
      initialized = false
      for (const [id, record] of listings.entries()) {
        if (record.controller) {
          record.epoch += 1
          record.controller.abort()
          record.controller = null
        }
        if (record.entries === undefined) {
          listings.delete(id)
          read.delete(id)
        }
      }
    },

    async syncWorkspaces(next, nextHome) {
      const added = next.filter((id) => !workspaces.includes(id)).map((id) => treeId(id))
      const removed = workspaces.filter((id) => !next.includes(id))
      workspaces = [...next]
      home = nextHome
      removed.forEach(forgetWorkspace)
      addExpanded(added)
      emit()
      if (initialized) {
        await loadReadableIds(added)
      }
    },

    async syncOpenFile(nextOpenFile) {
      const changed = nextOpenFile !== openFile
      if (initialized && !changed) {
        return
      }
      const firstInit = !initialized
      initialized = true
      openFile = nextOpenFile
      if (changed && nextOpenFile) {
        const parsed = parseTreeId(nextOpenFile)
        if (parsed) {
          current = parsed
        }
      }

      const idsToLoad: string[] = []
      if (firstInit) {
        for (const workspace of workspaces) {
          idsToLoad.push(treeId(workspace))
        }
      }
      if (nextOpenFile) {
        const ancestors = foldersOf(nextOpenFile)
        addExpanded(ancestors)
        idsToLoad.push(...ancestors)
      }
      emit()
      await loadReadableIds(idsToLoad)
    },

    async setExpanded(next) {
      const added = [...next].filter((id) => !expanded.has(id))
      expanded = new Set(next)
      emit()
      if (added.length > 0) {
        await loadReadableIds(added)
      }
    },

    activate(item) {
      current = item
      if (item.folder) {
        return { ok: true }
      }
      return finish({
        ok: true,
        navigateTo: { kind: 'file', workspace: item.workspace, path: item.path },
      })
    },

    async retryFolder(workspace, folder) {
      await loadFolder(workspace, folder, { force: true })
    },

    reportUnsaved(fileId, unsaved) {
      const previous = unsavedFile
      if (unsaved) {
        unsavedFile = fileId
      } else if (unsavedFile === fileId) {
        unsavedFile = undefined
      }
      if (previous !== unsavedFile && dialog?.kind === 'move') {
        emit()
      }
    },

    startNewFile(extension, workspace, folder) {
      const target = resolveFolderTarget(workspace, folder)
      if (!target || dialog?.pending) {
        return
      }
      const initialName = nextUntitledName(
        takenNamesIn(target.workspace, target.folder),
        'untitled',
        extension,
      )
      openInline(
        { kind: 'new-file', workspace: target.workspace, folder: target.folder, extension, initialName },
        treeId(target.workspace, target.folder),
        true,
      )
    },

    startNewFolder(workspace, folder) {
      const target = resolveFolderTarget(workspace, folder)
      if (!target || dialog?.pending) {
        return
      }
      const initialName = nextUntitledName(
        takenNamesIn(target.workspace, target.folder),
        'new_folder',
      )
      openInline(
        { kind: 'new-folder', workspace: target.workspace, folder: target.folder, initialName },
        treeId(target.workspace, target.folder),
        true,
      )
    },

    startRename(item) {
      if (item.path === '' || dialog?.pending) {
        return { ok: false }
      }
      if (holdsUnsaved(item)) {
        return finish({
          ok: false,
          notice: {
            tone: 'error',
            title: 'Save changes first',
            description: `Save ${unsavedPath()} before renaming.`,
          },
        })
      }
      current = item
      openInline({ kind: 'rename', item }, treeId(item.workspace, item.path), false)
      return { ok: true }
    },

    async submitInline(rawValue) {
      if (!inlineAction || inlineSubmitting) {
        return { ok: false }
      }
      const action = inlineAction
      const trimmed = rawValue.trim()

      if (action.kind === 'new-file') {
        if (!trimmed) {
          clearInlineState()
          return { ok: true }
        }
        const checked = checkNameInput(trimmed)
        if ('error' in checked) {
          setInlineErrorMessage(checked.error)
          return { ok: false, error: checked.error }
        }
        const matchesKnownExt = extensions.some((ext) =>
          checked.name.toLowerCase().endsWith(ext.toLowerCase()),
        )
        const finalName = matchesKnownExt ? checked.name : `${checked.name}${action.extension}`
        const content = finalName.toLowerCase().endsWith('.ipynb') ? emptyNotebookContent() : ''

        inlineSubmitting = true
        emit()
        try {
          const created = await track(
            storage.createFile(action.workspace, `${action.folder}${finalName}`, content),
          )
          await refreshWorkspace(action.workspace)
          inlineSubmitting = false
          clearInlineState(false)
          const navigateTo = revealCreatedFiles(action.workspace, [created.path])
          emit()
          return finish({ ok: true, navigateTo })
        } catch (error) {
          const message = toError(error, 'Could not create file.').message
          inlineSubmitting = false
          setInlineErrorMessage(message)
          return { ok: false, error: message }
        }
      }

      if (action.kind === 'new-folder') {
        if (!trimmed) {
          clearInlineState()
          return { ok: true }
        }
        const checked = checkNameInput(trimmed)
        if ('error' in checked) {
          setInlineErrorMessage(checked.error)
          return { ok: false, error: checked.error }
        }
        const folderPath = `${action.folder}${checked.name}/`
        const conflict = checkLocalFolderConflict(action.workspace, folderPath)
        if (conflict) {
          setInlineErrorMessage(conflict)
          return { ok: false, error: conflict }
        }
        const fullId = treeId(action.workspace, folderPath)
        const ancestors = foldersOf(fullId)
        const top = `${action.workspace}/`
        for (const ancestor of ancestors) {
          if (
            ancestor !== top &&
            !isServerFolder(action.workspace, ancestor.slice(top.length))
          ) {
            draftFolders.add(ancestor)
          }
        }
        draftFolders.add(fullId)
        addExpanded([...ancestors, fullId])
        current = { workspace: action.workspace, path: folderPath, folder: true }
        clearInlineState()
        void loadReadableIds(ancestors)
        return { ok: true }
      }

      // action.kind === 'rename'
      const currentName = baseName(action.item.path)
      if (!trimmed || trimmed === currentName) {
        clearInlineState()
        return { ok: true }
      }
      const checked = checkNameInput(trimmed)
      if ('error' in checked) {
        setInlineErrorMessage(checked.error)
        return { ok: false, error: checked.error }
      }
      let finalName = checked.name
      if (!action.item.folder) {
        const origDot = currentName.lastIndexOf('.')
        const origExt = origDot > 0 ? currentName.slice(origDot) : ''
        if (origExt && !checked.name.includes('.')) {
          finalName = `${checked.name}${origExt}`
        }
      }
      if (finalName === currentName) {
        clearInlineState()
        return { ok: true }
      }

      const from = action.item.path.replace(/\/$/, '')
      const to = `${parentOf(action.item.path)}${finalName}`
      const draftOnly = action.item.folder && isDraftOnly(action.item.workspace, action.item.path)

      if (draftOnly) {
        const conflict = checkLocalFolderConflict(action.item.workspace, `${to}/`)
        if (conflict) {
          setInlineErrorMessage(conflict)
          return { ok: false, error: conflict }
        }
        clearInlineState(false)
        const navigateTo = rewriteMovedState(action.item, to, true)
        emit()
        return finish({
          ok: true,
          notice: { tone: 'info', title: `Renamed ${from} to ${to}.` },
          navigateTo,
        })
      }

      inlineSubmitting = true
      emit()
      try {
        await track(storage.moveItem(action.item.workspace, from, to, action.item.folder))
        clearInlineState(false)
        inlineSubmitting = false
        const navigateTo = rewriteMovedState(action.item, to, false)
        const targetId = treeId(action.item.workspace, action.item.folder ? `${to}/` : to)
        const toLoad = action.item.folder ? [...foldersOf(targetId), targetId] : foldersOf(targetId)
        emit()
        await refreshWorkspace(action.item.workspace)
        await loadReadableIds(toLoad)
        return finish({
          ok: true,
          notice: { tone: 'info', title: `Renamed ${from} to ${to}.` },
          navigateTo,
        })
      } catch (error) {
        const message = toError(error, 'Could not rename.').message
        inlineSubmitting = false
        setInlineErrorMessage(message)
        return { ok: false, error: message }
      }
    },

    cancelInline() {
      if (inlineSubmitting) {
        return
      }
      clearInlineState()
    },

    openUpload(workspace, folder) {
      const target = resolveFolderTarget(workspace, folder)
      if (!target) {
        return
      }
      clearInlineState(false)
      dialog = {
        kind: 'upload',
        initialWorkspace: target.workspace,
        initialFolder: target.folder.replace(/\/$/, ''),
        pending: false,
        error: null,
      }
      emit()
    },

    openMove(item) {
      if (item.path === '') {
        return
      }
      clearInlineState(false)
      current = item
      dialog = { kind: 'move', item, pending: false, error: null }
      emit()
    },

    openDelete(item) {
      if (item.path === '') {
        return
      }
      clearInlineState(false)
      current = item
      dialog = { kind: 'delete', item, pending: false, error: null }
      emit()
    },

    closeDialog() {
      if (dialog?.pending) {
        return
      }
      dialog = null
      emit()
    },

    async submitUpload(request) {
      if (!dialog || dialog.kind !== 'upload' || dialog.pending) {
        return { ok: false }
      }
      const { workspace } = request
      dialog = { ...dialog, pending: true, error: null }
      emit()

      const created: string[] = []
      try {
        if (!hasWorkspace(workspace)) {
          throw new Error('This workspace is gone: pick another.')
        }
        const checkedFolder = checkOptionalFolderInput(request.folder)
        if ('error' in checkedFolder) {
          throw new Error(checkedFolder.error)
        }
        if (request.files.length === 0) {
          throw new Error('Choose at least one file to upload.')
        }
        const prepared: { path: string; content: string }[] = []
        const decoder = new TextDecoder('utf-8', { fatal: true })
        for (const file of request.files) {
          const dot = file.name.lastIndexOf('.')
          const ext = dot >= 0 ? file.name.slice(dot).toLowerCase() : ''
          if (!extensions.includes(ext)) {
            throw new Error(
              `${file.name}: unsupported file type. Accepted types: ${extensions.join(', ')}.`,
            )
          }
          if (file.size > CLIENT_MAX_UPLOAD_BYTES) {
            throw new Error(
              `${file.name} (${formatBytes(file.size)}) is too large to upload as text.`,
            )
          }
          let content: string
          try {
            content = decoder.decode(await file.arrayBuffer())
          } catch {
            throw new Error(`${file.name} is not valid UTF-8 text.`)
          }
          prepared.push({ path: `${checkedFolder.folder}${file.name}`, content })
        }

        for (const item of prepared) {
          const saved = await track(storage.createFile(workspace, item.path, item.content))
          created.push(saved.path)
        }

        await refreshWorkspace(workspace)
        dialog = null
        const navigateTo = revealCreatedFiles(workspace, created)
        emit()
        return finish({
          ok: true,
          notice: {
            tone: 'info',
            title:
              created.length === 1 ? `Uploaded ${created[0]}.` : `Uploaded ${created.length} files.`,
          },
          navigateTo,
        })
      } catch (error) {
        if (created.length > 0) {
          await refreshWorkspace(workspace)
          pruneDraftAncestors(workspace, created)
        }
        const err = toError(error, 'Could not upload files.')
        dialog = dialog && dialog.kind === 'upload' ? { ...dialog, pending: false, error: err } : null
        emit()
        return { ok: false, error: err.message }
      }
    },

    async submitMove(destination) {
      if (!dialog || dialog.kind !== 'move' || dialog.pending) {
        return { ok: false }
      }
      const { item } = dialog
      if (holdsUnsaved(item)) {
        const message = `Save ${unsavedPath()} first: it has changes not saved yet.`
        dialog = { ...dialog, error: new Error(message) }
        emit()
        return { ok: false, error: message }
      }
      const checkedDest = checkOptionalFolderInput(destination)
      if ('error' in checkedDest) {
        dialog = { ...dialog, error: new Error(checkedDest.error) }
        emit()
        return { ok: false, error: checkedDest.error }
      }
      const from = item.path.replace(/\/$/, '')
      const to = `${checkedDest.folder}${baseName(item.path)}`
      if (item.folder && `${to}/`.startsWith(item.path)) {
        const message = 'A folder cannot move into itself.'
        dialog = { ...dialog, error: new Error(message) }
        emit()
        return { ok: false, error: message }
      }

      const draftOnly = item.folder && isDraftOnly(item.workspace, item.path)
      if (draftOnly) {
        const conflict = checkLocalFolderConflict(item.workspace, `${to}/`)
        if (conflict) {
          dialog = { ...dialog, error: new Error(conflict) }
          emit()
          return { ok: false, error: conflict }
        }
        dialog = null
        const navigateTo = rewriteMovedState(item, to, true)
        emit()
        return finish({
          ok: true,
          notice: { tone: 'info', title: `Moved ${from} to ${to}.` },
          navigateTo,
        })
      }

      dialog = { ...dialog, pending: true, error: null }
      emit()
      try {
        await track(storage.moveItem(item.workspace, from, to, item.folder))
        dialog = null
        const navigateTo = rewriteMovedState(item, to, false)
        const targetId = treeId(item.workspace, item.folder ? `${to}/` : to)
        const toLoad = item.folder ? [...foldersOf(targetId), targetId] : foldersOf(targetId)
        emit()
        await refreshWorkspace(item.workspace)
        await loadReadableIds(toLoad)
        return finish({
          ok: true,
          notice: { tone: 'info', title: `Moved ${from} to ${to}.` },
          navigateTo,
        })
      } catch (error) {
        const err = toError(error, 'Could not move item.')
        dialog = dialog && dialog.kind === 'move' ? { ...dialog, pending: false, error: err } : null
        emit()
        return { ok: false, error: err.message }
      }
    },

    async confirmDelete() {
      if (!dialog || dialog.kind !== 'delete' || dialog.pending) {
        return { ok: false }
      }
      const { item } = dialog
      const what = item.folder ? 'folder' : 'file'
      const draftOnly = item.folder && isDraftOnly(item.workspace, item.path)

      const finishDelete = (): ExplorerNavigation | undefined => {
        const removedId = treeId(item.workspace, item.path)
        if (item.folder) {
          for (const id of [...draftFolders]) {
            if (id.startsWith(removedId)) {
              draftFolders.delete(id)
            }
          }
          if (!draftOnly) {
            for (const id of [...read]) {
              if (id.startsWith(removedId)) {
                read.delete(id)
                listings.get(id)?.controller?.abort()
                listings.delete(id)
              }
            }
          }
        }
        current = null
        const parsedOpen = openFile ? parseTreeId(openFile) : null
        if (parsedOpen && !parsedOpen.folder && parsedOpen.workspace === item.workspace) {
          const holds = item.folder
            ? parsedOpen.path.startsWith(item.path)
            : parsedOpen.path === item.path
          if (holds) {
            return { kind: 'index', ignoreBlocker: true }
          }
        }
        return undefined
      }

      if (draftOnly) {
        dialog = null
        const navigateTo = finishDelete()
        emit()
        return finish({
          ok: true,
          notice: { tone: 'info', title: `Deleted folder ${item.path}.` },
          navigateTo,
        })
      }

      dialog = { ...dialog, pending: true, error: null }
      emit()
      try {
        await track(storage.deleteItem(item.workspace, item.path, item.folder))
        dialog = null
        const navigateTo = finishDelete()
        emit()
        await refreshWorkspace(item.workspace)
        return finish({
          ok: true,
          notice: { tone: 'info', title: `Deleted ${what} ${item.path}.` },
          navigateTo,
        })
      } catch (error) {
        const err = toError(error, `Could not delete ${what}.`)
        dialog =
          dialog && dialog.kind === 'delete' ? { ...dialog, pending: false, error: err } : null
        emit()
        return { ok: false, error: err.message }
      }
    },

    clearError() {
      if (inlineError) {
        inlineError = null
        emit()
      }
      if (dialog?.error) {
        dialog = { ...dialog, error: null }
        emit()
      }
    },
  }
}
