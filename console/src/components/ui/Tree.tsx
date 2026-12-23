import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
  type Ref,
} from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon, type IconName } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { Menu, MenuContent, MenuTrigger } from '@/components/ui/Menu'
import { Tooltip } from '@/components/ui/Tooltip'
import { cn } from '@/lib/cn'

/** A branch's children while they are read, or why they could not be. */
export type TreeStatus = 'loading' | { error: unknown; retry: () => void }

/** Inline input shown inside a tree row for creating or renaming an item in place. */
export interface TreeInlineEdit {
  initialValue: string
  /** End index for initial selection (e.g. filename stem before extension); defaults to full length. */
  selectEnd?: number
  ariaLabel: string
  error?: string | null
  /** Increment on failed submit so the input reclaims focus even when the error text is unchanged. */
  errorTick?: number
  submitting?: boolean
  onSubmit: (value: string) => void
  onCancel: () => void
  onValueChange?: () => void
}

export interface TreeButton {
  icon: IconName
  /** Names the button, and shows as its tooltip. When `disabled`, says why. */
  label: string
  /** Dimmed. It stays in reach, so that its label can be read. */
  disabled?: boolean
  onClick: () => void
}

export interface TreeItem {
  /** Unique in the tree; `expanded` and `selected` name items by it. */
  id: string
  label: string
  icon?: IconName
  /** The icon while the branch is open: 'folder-open'. */
  openIcon?: IconName
  /** Muted text after the label, such as a count. */
  trailing?: ReactNode
  /** The ⋯ menu's `MenuItem`s. */
  actions?: ReactNode
  /** What the row is mostly used for, as a button at its right edge: under the pointer or with
   * the row's focus, and always on a touch screen. Without a ⋯ menu it covers `trailing`. */
  button?: TreeButton
  /** A branch's children, once read. Leave out for a leaf. */
  children?: TreeItem[]
  /** A branch whose children are not read yet. */
  branch?: boolean
  /** Set while its children are read, or when reading them failed. */
  status?: TreeStatus
  /** What the branch says when open and empty. */
  emptyLabel?: string
  /** When set, replaces the row's label with an inline input. */
  inlineEdit?: TreeInlineEdit
}

const isBranch = (item: TreeItem) =>
  item.branch === true || item.children !== undefined || item.status !== undefined

// 28px rows, 18px per level.
const INDENT = 18
const indent = (level: number) => ({ paddingLeft: 8 + (level - 1) * INDENT })

interface Node {
  item: TreeItem
  level: number
  parent: Node | undefined
  open: boolean
  /** The children shown: all of them, or while filtering, those on the way to a match. */
  kids: Node[]
}

/**
 * The tree's rows. With a filter, an item stays when its label matches or one of its read
 * descendants does; the branches on the way to a match open. A match keeps all its children.
 */
function buildNodes(
  items: TreeItem[],
  expanded: ReadonlySet<string>,
  needle: string,
  level = 1,
  parent?: Node,
): Node[] {
  const nodes: Node[] = []
  for (const item of items) {
    const matches =
      needle === '' || item.inlineEdit !== undefined || item.label.toLowerCase().includes(needle)
    const node: Node = { item, level, parent, open: false, kids: [] }
    node.kids = buildNodes(item.children ?? [], expanded, matches ? '' : needle, level + 1, node)
    if (!matches && node.kids.length === 0) {
      continue
    }
    node.open = isBranch(item) && (matches ? expanded.has(item.id) : true)
    nodes.push(node)
  }
  return nodes
}

/** The rows in reading order, as the arrow keys walk them. */
function flatten(nodes: Node[], into: Node[] = []): Node[] {
  for (const node of nodes) {
    into.push(node)
    if (node.open) {
      flatten(node.kids, into)
    }
  }
  return into
}

/**
 * A tree, after the WAI-ARIA tree pattern: one Tab stop (roving `tabindex`), arrow keys to
 * move, open and close, Home and End, Enter to activate, and typing a label's start to jump to
 * it. Shift+F10 opens a row's ⋯ menu.
 *
 * It holds no data: `items` describes what is read so far, and the owner reads a branch's
 * children when `onExpandedChange` opens it (marking it `status: 'loading'` meanwhile).
 * Expansion and selection are controlled, so a route can drive them.
 */
export function Tree({
  label,
  items,
  expanded,
  onExpandedChange,
  selected,
  onActivate,
  onItemKeyDown,
  menuFinalFocus,
  filter = '',
  status,
  empty,
  ref,
  className,
  'aria-invalid': invalid,
  'aria-describedby': describedBy,
}: {
  /** The tree's accessible name: "Catalog". */
  label: string
  items: TreeItem[]
  expanded: ReadonlySet<string>
  onExpandedChange: (expanded: Set<string>) => void
  /** The selected item's id, such as the open file's. */
  selected?: string
  /** A click or Enter on an item. A branch also opens or closes. */
  onActivate?: (item: TreeItem) => void
  /** Asked when a ⋯ menu closes: where the focus goes, if not back to the row. */
  menuFinalFocus?: () => HTMLElement | null
  /** Keys of the owner's, such as F2 to rename; `preventDefault` stops the tree's own. */
  onItemKeyDown?: (event: KeyboardEvent<HTMLElement>, item: TreeItem) => void
  /** Text to filter the read labels by. */
  filter?: string
  /** The top level while it is read, or why it could not be. */
  status?: TreeStatus
  /** What an empty tree shows. */
  empty?: ReactNode
  ref?: Ref<HTMLUListElement>
  className?: string
  /** For a tree that is a field of a form: nothing right is picked, and the id of what says so. */
  'aria-invalid'?: boolean
  'aria-describedby'?: string
}) {
  const treeId = useId()
  const [focused, setFocused] = useState<string>()
  // The row whose ⋯ menu is open.
  const [menuFor, setMenuFor] = useState<string>()
  // A menu opened from the keyboard starts on its first item, as a menu button's does.
  const menuFromKeyboard = useRef(false)
  useEffect(() => {
    if (menuFor === undefined || !menuFromKeyboard.current) {
      return
    }
    menuFromKeyboard.current = false
    const frame = requestAnimationFrame(() =>
      document.querySelector<HTMLElement>('[role="menu"] [role="menuitem"]')?.focus(),
    )
    return () => cancelAnimationFrame(frame)
  }, [menuFor])
  const elements = useRef(new Map<string, HTMLDivElement>())
  const typed = useRef({ text: '', at: 0 })

  const needle = filter.trim().toLowerCase()
  const nodes = buildNodes(items, expanded, needle)
  const rows = flatten(nodes)
  // Room for a finger on every row, once rows have a button.
  const hasButtons = rows.some((row) => row.item.button !== undefined)
  const hasInlineEdit = rows.some((row) => row.item.inlineEdit !== undefined)
  const hasInlineEditRef = useRef(hasInlineEdit)
  useEffect(() => {
    hasInlineEditRef.current = hasInlineEdit
  }, [hasInlineEdit])
  // The one row in the Tab order: the last focused, else the selected, else the first.
  const current =
    rows.find((node) => node.item.id === focused) ??
    rows.find((node) => node.item.id === selected) ??
    rows[0]

  function setOpen(item: TreeItem, open: boolean) {
    const next = new Set(expanded)
    if (open) {
      next.add(item.id)
    } else {
      next.delete(item.id)
    }
    onExpandedChange(next)
  }

  function focus(node: Node | undefined) {
    if (node) {
      setFocused(node.item.id)
      elements.current.get(node.item.id)?.focus()
    }
  }

  function activate(node: Node) {
    setFocused(node.item.id)
    if (isBranch(node.item)) {
      setOpen(node.item, !node.open)
    }
    onActivate?.(node.item)
  }

  function onKeyDown(event: KeyboardEvent<HTMLUListElement>) {
    // Keys typed in a row's menu or a Retry button are theirs.
    const target = event.target as HTMLElement
    if (target.getAttribute('role') !== 'treeitem' || !current) {
      return
    }
    const node = rows.find((row) => row.item.id === target.dataset.id) ?? current
    onItemKeyDown?.(event, node.item)
    if (event.defaultPrevented) {
      return
    }
    const index = rows.indexOf(node)
    const handled = () => event.preventDefault()

    switch (event.key) {
      case 'ArrowDown':
        handled()
        focus(rows[index + 1])
        return
      case 'ArrowUp':
        handled()
        focus(rows[index - 1])
        return
      case 'Home':
        handled()
        focus(rows[0])
        return
      case 'End':
        handled()
        focus(rows.at(-1))
        return
      case 'ArrowRight':
        handled()
        if (isBranch(node.item) && !node.open) {
          setOpen(node.item, true)
        } else if (node.open) {
          focus(node.kids[0])
        }
        return
      case 'ArrowLeft':
        handled()
        if (node.open && needle === '') {
          setOpen(node.item, false)
        } else {
          focus(node.parent)
        }
        return
      case 'Enter':
        handled()
        activate(node)
        return
      case 'F10':
      case 'ContextMenu':
        if (event.key === 'F10' && !event.shiftKey) return
        handled()
        if (node.item.actions) {
          menuFromKeyboard.current = true
          setMenuFor(node.item.id)
        }
        return
    }

    // Type-ahead: the next row whose label starts with what was typed in the last half second.
    if (event.key.length === 1 && event.key !== ' ' && !event.ctrlKey && !event.metaKey && !event.altKey) {
      const now = event.timeStamp
      const text = (now - typed.current.at < 500 ? typed.current.text : '') + event.key.toLowerCase()
      typed.current = { text, at: now }
      // A new search starts after the current row; a longer one may stay on it.
      const start = text.length === 1 ? index + 1 : index
      const order = [...rows.slice(start), ...rows.slice(0, start)]
      focus(order.find((row) => row.item.label.toLowerCase().startsWith(text)))
    }
  }

  if (items.length === 0 || status !== undefined) {
    return <div className={className}>{status ? <StatusRow status={status} level={0} /> : empty}</div>
  }
  if (rows.length === 0) {
    return (
      <p role="status" className={cn('px-2 text-sm text-muted', className)}>
        Nothing read so far matches “{filter.trim()}”.
      </p>
    )
  }

  function renderNodes(level: Node[]): ReactNode {
    return level.map((node, index) => {
      const { item } = node
      const branch = isBranch(item)
      const isSelected = item.id === selected
      const labelId = `${treeId}-${encodeURIComponent(item.id)}`
      const inlineEdit = item.inlineEdit
      // Beside a button, a long trailing text gives way to the label.
      const sharesRow = item.button !== undefined && item.trailing !== undefined
      return (
        // The row is the treeitem and its children's group sits beside it, so the row's name
        // is its own label and trailing text, not its children's too.
        <li key={item.id} role="none">
          <div
            ref={(element) => {
              if (element) {
                elements.current.set(item.id, element)
              } else {
                elements.current.delete(item.id)
              }
            }}
            role="treeitem"
            // The label and the trailing text, such as a count: what the row shows.
            aria-labelledby={
              inlineEdit
                ? undefined
                : item.trailing !== undefined
                  ? `${labelId} ${labelId}-trailing`
                  : labelId
            }
            aria-label={inlineEdit ? inlineEdit.ariaLabel : undefined}
            data-id={item.id}
            aria-level={node.level}
            aria-setsize={level.length}
            aria-posinset={index + 1}
            aria-expanded={branch ? node.open : undefined}
            aria-selected={isSelected}
            tabIndex={node === current ? 0 : -1}
            onFocus={(event) => event.target === event.currentTarget && setFocused(item.id)}
            onClick={inlineEdit ? undefined : () => activate(node)}
            style={indent(node.level)}
            className={cn(
              'group/row relative flex h-7 items-center gap-1.5 rounded-md pr-1 text-sm text-text',
              hasButtons && '[@media(hover:none)]:h-9',
              !inlineEdit && 'cursor-pointer select-none',
              'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent',
              isSelected && !inlineEdit ? 'bg-info-bg font-semibold text-info' : !inlineEdit && 'hover:bg-hover',
            )}
          >
            <span className="flex w-4 shrink-0 justify-center text-muted">
              {branch && <Icon name={node.open ? 'chevron-down' : 'chevron-right'} size={14} />}
            </span>
            {item.icon && (
              <Icon
                name={node.open && item.openIcon ? item.openIcon : item.icon}
                className={cn('shrink-0', isSelected && !inlineEdit ? 'text-info' : 'text-muted')}
              />
            )}
            {inlineEdit ? (
              <InlineTreeInput key={item.id} edit={inlineEdit} />
            ) : (
              <>
                <span id={labelId} className={cn('min-w-0 truncate', sharesRow ? 'flex-initial' : 'flex-1')}>
                  <Highlight text={item.label} needle={needle} />
                </span>
                {item.trailing !== undefined && (
                  // The space keeps the label and the trailing text apart in the row's text; a flex
                  // row does not render it.
                  <>
                    {' '}
                    <span
                      id={`${labelId}-trailing`}
                      title={item.button && typeof item.trailing === 'string' ? item.trailing : undefined}
                      className={cn(
                        'text-xs font-normal text-muted',
                        sharesRow ? 'min-w-8 flex-1 truncate pr-1 text-right' : 'shrink-0',
                        // Only out of sight: it stays part of the row's name.
                        item.button &&
                          !item.actions &&
                          '[@media(hover:hover)]:group-hover/row:opacity-0 [@media(hover:hover)]:group-focus-visible/row:opacity-0',
                      )}
                    >
                      {item.trailing}
                    </span>
                  </>
                )}
                {item.button && (
                  <RowButton button={item.button} over={item.trailing !== undefined && !item.actions} />
                )}
                {item.actions && (
                  <Menu open={menuFor === item.id} onOpenChange={(open) => setMenuFor(open ? item.id : undefined)}>
                    <MenuTrigger
                      tabIndex={-1}
                      aria-label={`Actions for ${item.label}`}
                      onClick={(event) => event.stopPropagation()}
                      render={
                        <Button
                          type="button"
                          variant="quiet"
                          size="sm"
                          iconOnly
                          className={cn(
                            'size-6 shrink-0 border-transparent text-muted hover:text-text data-[popup-open]:opacity-100',
                            isSelected
                              ? 'opacity-100'
                              : 'opacity-0 group-hover/row:opacity-100 group-focus-visible/row:opacity-100',
                            hasButtons && '[@media(hover:none)]:size-9 [@media(hover:none)]:opacity-100',
                          )}
                        />
                      }
                    >
                      <Icon name="more" />
                    </MenuTrigger>
                    <MenuContent
                      align="start"
                      className="min-w-44"
                      // Back to the row so arrow keys keep working, unless an inline input just opened
                      // or the owner has a better place.
                      finalFocus={() =>
                        hasInlineEditRef.current
                          ? false
                          : (menuFinalFocus?.() ?? elements.current.get(item.id) ?? true)
                      }
                      // A click in the menu reaches the row through the portal, and would open it
                      // after the item's own action.
                      onClick={(event) => event.stopPropagation()}
                    >
                      {item.actions}
                    </MenuContent>
                  </Menu>
                )}
              </>
            )}
          </div>
          {inlineEdit?.error && (
            <p role="alert" style={indent(node.level)} className="m-0 py-0.5 pr-2 text-xs text-danger">
              <span className="block pl-5">{inlineEdit.error}</span>
            </p>
          )}
          {node.open && (
            <ul role="group" aria-busy={item.status === 'loading' || undefined} className="m-0 list-none p-0">
              {node.kids.length > 0 ? (
                <>
                  {renderNodes(node.kids)}
                  {item.status !== undefined && <StatusRow status={item.status} level={node.level} />}
                </>
              ) : item.status !== undefined ? (
                <StatusRow status={item.status} level={node.level} />
              ) : (
                <li role="none" style={indent(node.level + 1)} className="flex h-7 items-center text-sm text-muted">
                  <span style={{ marginLeft: 22 }}>{item.emptyLabel ?? 'Empty'}</span>
                </li>
              )}
            </ul>
          )}
        </li>
      )
    })
  }

  return (
    <ul
      ref={ref}
      role="tree"
      aria-label={label}
      aria-invalid={invalid || undefined}
      aria-describedby={describedBy}
      onKeyDown={onKeyDown}
      className={cn('m-0 list-none p-0', className)}
    >
      {renderNodes(nodes)}
    </ul>
  )
}

/** A row's `button`; `over` puts it on top of the trailing text where there is a pointer. */
function RowButton({ button, over }: { button: TreeButton; over: boolean }) {
  return (
    <Tooltip label={button.label}>
      <Button
        type="button"
        variant="quiet"
        size="sm"
        iconOnly
        tabIndex={-1}
        aria-label={button.label}
        aria-disabled={button.disabled || undefined}
        // The focus stays where it is: what the button acts on may close without it.
        onMouseDown={(event: MouseEvent) => event.preventDefault()}
        onClick={(event: MouseEvent) => {
          event.stopPropagation()
          button.onClick()
        }}
        className={cn(
          'size-6 shrink-0 border-transparent opacity-0 [@media(hover:none)]:size-9',
          over && '[@media(hover:hover)]:absolute [@media(hover:hover)]:right-1',
          button.disabled
            ? 'cursor-not-allowed text-muted group-hover/row:opacity-55 group-focus-visible/row:opacity-55 [@media(hover:none)]:opacity-55'
            : 'text-accent group-hover/row:opacity-100 group-focus-visible/row:opacity-100 [@media(hover:none)]:opacity-100',
        )}
      >
        <Icon name={button.icon} />
      </Button>
    </Tooltip>
  )
}

/** "Loading…", or the error with Retry, in place of a branch's children. */
function StatusRow({ status, level }: { status: TreeStatus; level: number }) {
  const Tag = level === 0 ? 'div' : 'li'
  return (
    <Tag role={level === 0 ? undefined : 'none'} style={indent(level + 1)} className="text-sm">
      <div style={{ marginLeft: 22 }}>
        {status === 'loading' ? (
          <p role="status" className="m-0 flex h-7 items-center text-muted">
            Loading…
          </p>
        ) : (
          <div className="flex flex-wrap items-center gap-x-2 py-1 [&>p]:m-0">
            <ErrorMessage error={status.error} />
            <Button type="button" variant="quiet" size="sm" onClick={status.retry}>
              Retry
            </Button>
          </div>
        )}
      </div>
    </Tag>
  )
}

/** Inline input shown inside a tree row, guarding against StrictMode synthetic blur. */
function InlineTreeInput({ edit }: { edit: TreeInlineEdit }) {
  const [value, setValue] = useState(edit.initialValue)
  const inputRef = useRef<HTMLInputElement>(null)
  const mountedRef = useRef(false)
  const focusedOnceRef = useRef(false)
  const cancelledRef = useRef(false)
  const initialSelectionRef = useRef({
    end: edit.selectEnd ?? edit.initialValue.length,
  })

  useEffect(() => {
    mountedRef.current = true
    const frame = requestAnimationFrame(() => {
      const input = inputRef.current
      if (!input || !mountedRef.current) {
        return
      }
      input.focus()
      input.setSelectionRange(0, initialSelectionRef.current.end)
    })
    return () => {
      mountedRef.current = false
      cancelAnimationFrame(frame)
    }
  }, [])

  useEffect(() => {
    if (!edit.error) {
      return
    }
    const frame = requestAnimationFrame(() => {
      if (mountedRef.current) {
        inputRef.current?.focus()
      }
    })
    return () => cancelAnimationFrame(frame)
  }, [edit.error, edit.errorTick])

  return (
    <Input
      ref={inputRef}
      type="text"
      value={value}
      autoComplete="off"
      spellCheck={false}
      aria-label={edit.ariaLabel}
      aria-invalid={Boolean(edit.error)}
      disabled={edit.submitting}
      onClick={(event) => event.stopPropagation()}
      onFocus={() => {
        focusedOnceRef.current = true
      }}
      onChange={(event) => {
        setValue(event.target.value)
        edit.onValueChange?.()
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.preventDefault()
          event.stopPropagation()
          if (!edit.submitting) {
            edit.onSubmit(value)
          }
        } else if (event.key === 'Escape') {
          event.preventDefault()
          event.stopPropagation()
          cancelledRef.current = true
          edit.onCancel()
        }
      }}
      onBlur={() => {
        if (mountedRef.current && focusedOnceRef.current && !cancelledRef.current && !edit.submitting) {
          edit.onSubmit(value)
        }
      }}
      className={cn(
        'h-6 min-w-0 flex-1 rounded-sm border bg-bg px-1.5 text-sm font-normal text-text outline-none',
        edit.error
          ? 'border-danger focus:border-danger'
          : 'border-border-field focus:border-accent',
      )}
    />
  )
}

/** The label with the filter's match marked. */
function Highlight({ text, needle }: { text: string; needle: string }) {
  const at = needle ? text.toLowerCase().indexOf(needle) : -1
  if (at < 0) {
    return text
  }
  return (
    <>
      {text.slice(0, at)}
      <mark className="rounded-sm bg-warn-bg text-inherit">{text.slice(at, at + needle.length)}</mark>
      {text.slice(at + needle.length)}
    </>
  )
}
