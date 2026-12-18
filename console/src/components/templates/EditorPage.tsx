import type { ReactNode } from 'react'
import { Breadcrumb, type BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { cn } from '@/lib/cn'

export type SaveState = 'saved' | 'unsaved' | 'saving'

const SAVE_STATE: Record<SaveState, { label: string; dot: string }> = {
  saved: { label: 'Saved', dot: 'bg-ok' },
  unsaved: { label: 'Unsaved changes', dot: 'bg-warn' },
  saving: { label: 'Saving…', dot: 'bg-info' },
}

/**
 * The Editor template: full bleed and full height, for a workspace file or the SQL editor.
 * A toolbar (the file's path, its save state, the actions: Save, later Run and Publish),
 * the editor, and a status bar. It fills its parent: an `Explorer`'s main area, or a page
 * that gives it a height.
 */
export function EditorPage({
  path,
  saveState,
  actions,
  status,
  statusEnd,
  children,
}: {
  /** The file's path, its name last. */
  path: BreadcrumbItem[]
  saveState?: SaveState
  actions?: ReactNode
  /** The status bar's start: the file's type, who edited it last. */
  status?: ReactNode
  /** The status bar's end: the cursor's line and column. */
  statusEnd?: ReactNode
  /** The editor, which scrolls itself. */
  children: ReactNode
}) {
  return (
    <div className="flex h-full min-h-0 flex-col bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border py-2.5 pr-4 pl-6 max-md:pl-4">
        <div className="flex min-w-0 items-center gap-3">
          <Breadcrumb items={path} label="File path" mono className="whitespace-nowrap text-code" />
          {saveState && (
            <span role="status" className="flex shrink-0 items-center gap-1.5 text-sm text-muted">
              <span aria-hidden="true" className={cn('size-2 rounded-full', SAVE_STATE[saveState].dot)} />
              {SAVE_STATE[saveState].label}
            </span>
          )}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
      <div className="min-h-0 flex-1 overflow-auto">{children}</div>
      {(status || statusEnd) && (
        <div className="flex justify-between gap-4 border-t border-border bg-bg py-1.5 pr-4 pl-6 text-sm text-muted max-md:pl-4">
          <span className="truncate">{status}</span>
          <span className="shrink-0">{statusEnd}</span>
        </div>
      )}
    </div>
  )
}
