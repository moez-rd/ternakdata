import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState, type ComponentType } from 'react'
import { expect, userEvent, waitFor, within } from 'storybook/test'
import type { Catalog, FileType, TableDescription } from '@/api/client'
import { EditorPage } from '@/components/templates/EditorPage'
import { Explorer } from '@/components/templates/Explorer'
import { EmptyState } from '@/components/ui/EmptyState'
import { catalogsQuery, namespacesQuery, tableQuery, tablesQuery } from '@/features/catalogs/api'
import { InsertCatalogTree } from '@/features/catalogs/InsertCatalogTree'
import { NameTargetLine, NameTargetText } from '@/features/catalogs/NameTargetLine'
import { EditorFor } from '@/features/workspaces/editors/EditorFor'
import { createNameTarget, NameTargetContext } from '@/features/workspaces/editors/nameTarget'

const PROJECT = 'farm-analytics'

const LAB: Catalog = {
  id: '0d8c1c5e-0000-4000-8000-000000000001',
  display_name: 'Lab',
  sql_name: 'lab',
  description: '',
  status: 'active',
  status_message: null,
  bucket: 'lab',
  created_at: '2026-12-01T08:00:00Z',
  updated_at: '2026-12-01T08:00:00Z',
  may_write: false,
  writable_namespaces: [],
}

const TABLES: Record<string, [name: string, type: string][]> = {
  '2026 orders': [
    ['order_id', 'long'],
    ['amount', 'decimal(12, 2)'],
  ],
  orders: [
    ['order_id', 'long'],
    ['status', 'string'],
    ['amount', 'decimal(12, 2)'],
    ['unit price', 'decimal(12, 2)'],
    ['delivery', 'struct<street: string, city: string, postcode: string>'],
  ],
}

function withCatalog(Story: ComponentType) {
  const [client] = useState(() => {
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
    client.setQueryData(catalogsQuery(PROJECT).queryKey, [LAB])
    client.setQueryData(namespacesQuery(PROJECT, 'lab', []).queryKey, [['shop']])
    client.setQueryData(namespacesQuery(PROJECT, 'lab', ['shop']).queryKey, [])
    client.setQueryData(tablesQuery(PROJECT, 'lab', ['shop']).queryKey, Object.keys(TABLES))
    for (const [table, columns] of Object.entries(TABLES)) {
      const described: Pick<TableDescription, 'columns'> = {
        columns: columns.map(([name, type]) => ({ name, type, required: false, doc: null })),
      }
      client.setQueryData(tableQuery(PROJECT, 'lab', ['shop'], table).queryKey, described as TableDescription)
    }
    return client
  })
  return (
    <QueryClientProvider client={client}>
      <Story />
    </QueryClientProvider>
  )
}

const cell = (cell_type: string, id: string, source: string, metadata = {}) => ({ cell_type, id, metadata, source })

const FILES: Record<string, { type: FileType; content: string }> = {
  'load_targets.py': {
    type: { extension: '.py', media_type: 'text/x-python', editor: 'code', language: 'python' },
    content: 'targets = spark.table()\n',
  },
  'orders.sql': {
    type: { extension: '.sql', media_type: 'application/sql', editor: 'code', language: 'sql' },
    content: 'select \nfrom lab.shop.orders\n',
  },
  'check_orders.ipynb': {
    type: { extension: '.ipynb', media_type: 'application/x-ipynb+json', editor: 'notebook', language: 'python' },
    content: JSON.stringify({
      nbformat: 4,
      nbformat_minor: 5,
      metadata: { kernelspec: { language: 'python' } },
      cells: [
        cell('markdown', 'intro', '# Check orders'),
        cell('code', 'unpaid', 'select \nfrom lab.shop.orders\nwhere not paid', { language: 'sql' }),
        cell('code', 'count', 'orders = spark.table()\norders.count()'),
      ],
    }),
  },
}

/** The Workspace page, without its files: `file` is open. */
function Page({ file }: { file?: keyof typeof FILES }) {
  const [names] = useState(createNameTarget)
  const [view, setView] = useState('Catalog')
  const [content, setContent] = useState<string>()
  const opened = file ? FILES[file] : undefined
  return (
    <NameTargetContext value={names}>
      <Explorer
        name="storybook-catalog"
        label="Workspace"
        title="Workspace"
        view={view}
        onViewChange={setView}
        onPanelFocusChange={names.setPanelFocused}
        views={[
          { label: 'Files', panel: <p className="px-2 text-muted">The files.</p> },
          { label: 'Catalog', panel: <InsertCatalogTree project={PROJECT} />, footer: <NameTargetLine /> },
        ]}
      >
        {file && opened ? (
          <EditorPage path={[{ label: file }]} saveState={content === undefined ? 'saved' : 'unsaved'}>
            <EditorFor initial={opened.content} fileType={opened.type} label={file} onChange={setContent} />
          </EditorPage>
        ) : (
          <EmptyState title="No file open" className="m-8">
            Pick a file in the panel.
          </EmptyState>
        )}
      </Explorer>
    </NameTargetContext>
  )
}

/** Opens `lab.shop.orders`, so that its columns show. */
async function openOrders(canvas: ReturnType<typeof within>) {
  await userEvent.click(await canvas.findByRole('treeitem', { name: 'shop' }))
  await userEvent.click(await canvas.findByRole('treeitem', { name: 'orders' }))
  await canvas.findByRole('treeitem', { name: /^amount/ })
}

const meta = preview.meta({
  title: 'Features/Catalogs/Catalog beside an editor',
  decorators: [withCatalog, withRouter(`/p/${PROJECT}/workspace`)],
  parameters: { layout: 'fullscreen' },
  args: { file: 'orders.sql' },
  render: (args: { file?: keyof typeof FILES }) => <Page {...args} />,
})

/** A row's >> shows under the pointer or with the row's focus. The file takes a name at its end
 * until its cursor is put somewhere. */
export const File = meta.story({
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement)
    await openOrders(canvas)
    await expect(canvas.getByText('Inserts into orders.sql, at the end')).toBeVisible()
  },
})

/** Columns inserted one after another, from the keyboard: the focus stays on the row. */
export const SeveralColumns = meta.story({
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement)
    await openOrders(canvas)
    const text = canvas.getByRole('textbox', { name: 'orders.sql' })
    text.focus()
    await userEvent.keyboard('{End}')
    const row = canvas.getByRole('treeitem', { name: /^order_id/ })
    row.focus()
    await userEvent.keyboard('{Control>}{Enter}{/Control}{ArrowDown}{Control>}{Enter}{/Control}')
    await userEvent.keyboard('{ArrowDown}{ArrowDown}{Control>}{Enter}{/Control}')
    await expect(text).toHaveTextContent('select order_id, status, `unit price`from lab.shop.orders')
    await expect(canvas.getByRole('treeitem', { name: /^unit price/ })).toHaveFocus()
    await expect(canvas.getByRole('status')).toHaveTextContent('Added unit price to orders.sql')
  },
})

/** Python takes a name in quotes. */
export const PythonFile = meta.story({
  args: { file: 'load_targets.py' },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement)
    await openOrders(canvas)
    const text = canvas.getByRole('textbox', { name: 'load_targets.py' })
    text.focus()
    await userEvent.keyboard('{End}{ArrowLeft}')
    await userEvent.click(canvas.getByRole('button', { name: /^Insert orders/ }))
    await expect(text).toHaveTextContent('targets = spark.table("lab.shop.orders")')
    await expect(text).toHaveFocus()
  },
})

/** Until a cell is used, a name has nowhere to go: the buttons are dimmed and say why. */
export const NotebookWithoutCursor = meta.story({
  args: { file: 'check_orders.ipynb' },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement)
    await openOrders(canvas)
    const [button] = canvas.getAllByRole('button', { name: 'Click in a cell to insert names' })
    await expect(button).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(button!)
    await expect(canvas.getByRole('status')).toHaveTextContent('Click in a cell to insert names')
  },
})

/** The cell last used takes the name, and shows its cursor while the focus is in the panel. */
export const NotebookCell = meta.story({
  args: { file: 'check_orders.ipynb' },
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement)
    await openOrders(canvas)
    canvas.getByRole('textbox', { name: 'Cell 2, sql' }).focus()
    await userEvent.keyboard('{End}')
    canvas.getByRole('treeitem', { name: /^amount/ }).focus()
    await waitFor(() => expect(canvas.getByText('Inserts into Cell 2, line 1')).toBeVisible())
  },
})

export const NoFile = meta.story({ args: { file: undefined }, play: ({ canvasElement }) => openOrders(within(canvasElement)) })

/** Each thing the line below the tree says. */
export const Line = meta.story({
  parameters: { layout: 'padded' },
  render: () => (
    <div className="flex w-72 flex-col gap-4">
      {[
        { place: { editor: 'Cell 2', line: 1 }, notebook: true, message: null },
        { place: { editor: 'a_file_with_quite_a_long_name.py', line: 4 }, notebook: false, message: null },
        { place: { editor: 'load_targets.py', line: null }, notebook: false, message: null },
        {
          place: { editor: 'Cell 2', line: 1 },
          notebook: true,
          message: { text: 'Added amount to Cell 2', inserted: true, id: 1 },
        },
        { place: null, notebook: true, message: null },
        { place: null, notebook: false, message: null },
      ].map((state, index) => (
        <NameTargetText key={index} state={state} />
      ))}
    </div>
  ),
})
