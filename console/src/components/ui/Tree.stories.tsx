import preview from '#.storybook/preview'
import { useRef, useState } from 'react'
import { expect, fn, userEvent, within } from 'storybook/test'
import { Icon, type IconName } from '@/components/Icon'
import { FilterInput } from './FilterInput'
import { MenuItem } from './Menu'
import { Tree, type TreeItem, type TreeStatus } from './Tree'

const table = (namespace: string, name: string, rows: string): TreeItem => ({
  id: `${namespace}.${name}`,
  label: name,
  icon: 'table',
  trailing: rows,
  actions: (
    <MenuItem>
      <Icon name="copy" />
      Copy name
    </MenuItem>
  ),
})

const namespace = (id: string, children: TreeItem[]): TreeItem => ({
  id,
  label: id.split('.').at(-1) ?? id,
  icon: 'folder',
  openIcon: 'folder-open',
  children,
  emptyLabel: 'No tables or volumes',
})

// The catalog `main`, everything read.
const CATALOG: TreeItem[] = [
  namespace('raw', [
    namespace('raw.shop', [
      table('raw.shop', 'orders', '1.3M'),
      table('raw.shop', 'order_items', '4.9M'),
      table('raw.shop', 'customers', '48K'),
      table('raw.shop', 'products', '2.3K'),
    ]),
    namespace('raw.payments', [table('raw.payments', 'charges', '310K'), table('raw.payments', 'refunds', '4.1K')]),
    namespace('raw.web', [table('raw.web', 'events', '92M')]),
  ]),
  namespace('analytics', [table('analytics', 'daily_revenue', '-'), table('analytics', 'customer_ltv', '48K')]),
  namespace('landing', [{ id: 'landing.supplier_files', label: 'supplier_files', icon: 'volume', trailing: '312 files' }]),
  namespace('scratch', []),
]

function Catalog({
  initiallyExpanded = [],
  initialFilter = '',
  selected,
  onActivate,
}: {
  initiallyExpanded?: string[]
  initialFilter?: string
  selected?: string
  onActivate?: (item: TreeItem) => void
}) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set(initiallyExpanded))
  const [filter, setFilter] = useState(initialFilter)
  return (
    <div className="flex w-72 flex-col gap-2">
      <FilterInput label="Filter tables and volumes" value={filter} onChange={setFilter} />
      <Tree
        label="Catalog main"
        items={CATALOG}
        expanded={expanded}
        onExpandedChange={setExpanded}
        selected={selected}
        onActivate={onActivate}
        filter={filter}
      />
    </div>
  )
}

const meta = preview.meta({
  args: { onActivate: fn() },
  render: (args) => <Catalog initiallyExpanded={['raw', 'raw.shop']} selected="raw.shop.orders" {...args} />,
})

/**
 * A catalog: namespaces, then their tables and volumes, with row counts. Hover, focus or
 * selection shows a row's ⋯ menu; Shift+F10 opens it from the keyboard.
 */
export const CatalogTree = meta.story()

/**
 * Filtering searches the labels read so far. The namespaces on the way to a match open, and a
 * matching namespace keeps its tables.
 */
export const Filtered = meta.story({
  render: (args) => <Catalog initialFilter="order" {...args} />,
})

/** Walks the tree with the keyboard alone. */
export const Keyboard = meta.story({
  render: (args) => <Catalog {...args} />,
  play: async ({ canvasElement, args }) => {
    const canvas = within(canvasElement)
    const item = (name: string) => canvas.getByRole('treeitem', { name: new RegExp(`^${name}\\b`) })

    // One Tab stop: the first row.
    await userEvent.click(canvas.getByRole('searchbox'))
    await userEvent.tab()
    await expect(item('raw')).toHaveFocus()

    // Right opens, then goes to the first child; Down moves on.
    await userEvent.keyboard('{ArrowRight}')
    await expect(item('raw')).toHaveAttribute('aria-expanded', 'true')
    await userEvent.keyboard('{ArrowRight}')
    await expect(item('shop')).toHaveFocus()
    await userEvent.keyboard('{ArrowDown}')
    await expect(item('payments')).toHaveFocus()

    // Left goes to the parent, then closes it.
    await userEvent.keyboard('{ArrowLeft}')
    await expect(item('raw')).toHaveFocus()
    await userEvent.keyboard('{ArrowLeft}')
    await expect(item('raw')).toHaveAttribute('aria-expanded', 'false')

    // End and Home.
    await userEvent.keyboard('{End}')
    await expect(item('scratch')).toHaveFocus()
    await userEvent.keyboard('{Home}')
    await expect(item('raw')).toHaveFocus()

    // Typing a label's start jumps to it.
    await userEvent.keyboard('la')
    await expect(item('landing')).toHaveFocus()

    // Enter on a leaf activates it.
    await userEvent.keyboard('{ArrowRight}{ArrowRight}{Enter}')
    await expect(args.onActivate).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'landing.supplier_files' }))

    // Still one Tab stop: Tab leaves the tree.
    await userEvent.tab()
    await expect(canvasElement.contains(document.activeElement) && document.activeElement?.getAttribute('role')).not.toBe('treeitem')
  },
})

// What each namespace holds, read on demand. `legacy` fails the first time.
const CHILDREN: Record<string, TreeItem[]> = {
  shop: [
    { id: 'shop.orders', label: 'orders', icon: 'table' },
    { id: 'shop.customers', label: 'customers', icon: 'table' },
  ],
  web: [{ id: 'web.events', label: 'events', icon: 'table' }],
  legacy: [{ id: 'legacy.orders_2019', label: 'orders_2019', icon: 'table' }],
}

function LazyCatalog() {
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const [read, setRead] = useState<Record<string, TreeItem[] | TreeStatus>>({})
  // Whether legacy failed once already; a ref, so a Retry made earlier sees it.
  const failed = useRef(false)

  function load(id: string) {
    setRead((before) => ({ ...before, [id]: 'loading' }))
    setTimeout(() => {
      const fails = id === 'legacy' && !failed.current
      failed.current ||= fails
      setRead((before) => ({
        ...before,
        [id]: fails
          ? { error: new Error('The catalog server did not answer in time.'), retry: () => load(id) }
          : CHILDREN[id],
      }))
    }, 800)
  }

  const items: TreeItem[] = Object.keys(CHILDREN).map((id) => {
    const state = read[id]
    return {
      id,
      label: id,
      icon: 'folder',
      openIcon: 'folder-open',
      branch: true,
      ...(Array.isArray(state) ? { children: state } : { status: state }),
    }
  })

  return (
    <div className="w-72">
      <Tree
        label="Catalog main"
        items={items}
        expanded={expanded}
        onExpandedChange={(next) => {
          for (const id of next) {
            if (!expanded.has(id) && read[id] === undefined) {
              load(id)
            }
          }
          setExpanded(next)
        }}
      />
    </div>
  )
}

/**
 * Children are read when a branch first opens: a loading row meanwhile. `legacy` fails the
 * first time, and its Retry reads it again.
 */
export const LazyLoading = meta.story({ render: () => <LazyCatalog /> })

const file = (path: string): TreeItem => ({
  id: path,
  label: path.split('/').at(-1) ?? path,
  icon: 'file',
  actions: (
    <>
      <MenuItem>
        <Icon name="rename" />
        Rename or move
      </MenuItem>
      <MenuItem className="text-danger">
        <Icon name="delete" />
        Delete
      </MenuItem>
    </>
  ),
})

const folder = (path: string, children: TreeItem[]): TreeItem => ({
  id: path,
  label: path.replace(/\/$/, '').split('/').at(-1) ?? path,
  icon: 'folder',
  openIcon: 'folder-open',
  children,
})

const workspace = (name: string, icon: IconName, children: TreeItem[]): TreeItem => ({
  id: `${name}/`,
  label: name,
  icon,
  children,
})

const WORKSPACES: TreeItem[] = [
  workspace('Shared', 'workspace-shared', [
    folder('Shared/etl/', [file('Shared/etl/daily_orders.sql'), file('Shared/etl/clean_customers.py')]),
    folder('Shared/reports/', [file('Shared/reports/weekly.ipynb')]),
  ]),
  workspace('Finance', 'workspace-shared', [file('Finance/budget.sql')]),
  workspace('Mine', 'workspace-private', [file('Mine/scratch.sql')]),
]

/** The files of workspaces, open and closed, the open file selected, as the route says. */
export const WorkspaceTree = meta.story({
  render: () => {
    const [expanded, setExpanded] = useState<Set<string>>(new Set(['Mine/', 'Shared/', 'Shared/etl/']))
    return (
      <div className="w-72">
        <Tree
          label="Files"
          items={WORKSPACES}
          expanded={expanded}
          onExpandedChange={setExpanded}
          selected="Shared/etl/daily_orders.sql"
        />
      </div>
    )
  },
})
