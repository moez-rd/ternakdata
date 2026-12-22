import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { Link } from '@tanstack/react-router'
import type { RunStatus } from '@/api/client'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { Banner } from '@/components/ui/Banner'
import { EmptyState } from '@/components/ui/EmptyState'
import { buttonStyles } from '@/lib/styles'
import { ListPage, type ListColumn } from './ListPage'

interface Ingestion {
  name: string
  connection: string
  target: string
  lastRun: RunStatus | null
  lastRunAt: string | null
  lastRunOrder: number
  createdBy: string
}

const INGESTIONS: Ingestion[] = [
  { name: 'payments_api', connection: 'stripe', target: 'main.raw.payments', lastRun: 'failed', lastRunAt: 'Today 08:00', lastRunOrder: 5, createdBy: 'Ayu Pratama' },
  { name: 'shop_customers', connection: 'shop_db', target: 'main.raw.shop', lastRun: 'succeeded', lastRunAt: 'Yesterday 23:10', lastRunOrder: 3, createdBy: 'Ayu Pratama' },
  { name: 'shop_orders', connection: 'shop_db', target: 'main.raw.shop', lastRun: 'running', lastRunAt: 'Today 10:42', lastRunOrder: 6, createdBy: 'Budi Santoso' },
  { name: 'shop_products', connection: 'shop_db', target: 'main.raw.shop', lastRun: 'succeeded', lastRunAt: 'Yesterday 23:12', lastRunOrder: 4, createdBy: 'Budi Santoso' },
  { name: 'supplier_files', connection: 'supplier_sftp', target: 'main.raw.suppliers', lastRun: null, lastRunAt: null, lastRunOrder: 0, createdBy: 'Ayu Pratama' },
  { name: 'web_events', connection: 'events_api', target: 'main.raw.web', lastRun: 'cancelled', lastRunAt: 'Mon 14:03', lastRunOrder: 1, createdBy: 'Budi Santoso' },
]

const COLUMNS: ListColumn<Ingestion>[] = [
  {
    header: 'Name',
    rowHeader: true,
    width: '22%',
    sortValue: (row) => row.name,
    cell: (row) => (
      <Link to="/p/$project/ingestions/$ingestion" params={{ project: 'sales-analytics', ingestion: row.name }}>
        {row.name}
      </Link>
    ),
  },
  { header: 'Connection', width: '16%', sortValue: (row) => row.connection, cell: (row) => row.connection },
  { header: 'Target', width: '20%', cell: (row) => row.target },
  {
    header: 'Last run',
    width: '12%',
    cell: (row) => (row.lastRun ? <StatusBadge status={row.lastRun} /> : '-'),
  },
  {
    header: 'Last run at',
    width: '15%',
    sortValue: (row) => (row.lastRunAt ? row.lastRunOrder : null),
    cell: (row) => row.lastRunAt ?? '-',
  },
  { header: 'Created by', width: '15%', cell: (row) => row.createdBy },
]

const create = (
  <Link to="/p/$project/ingestions/new" params={{ project: 'sales-analytics' }} className={buttonStyles()}>
    <Icon name="plus" />
    Create ingestion
  </Link>
)

const meta = preview.meta({
  component: ListPage<Ingestion>,
  decorators: [withRouter('/p/sales-analytics/ingestions')],
  parameters: { layout: 'fullscreen' },
  args: {
    breadcrumb: [{ label: 'sales-analytics', to: '/p/$project', params: { project: 'sales-analytics' } }, { label: 'Ingestions' }],
    title: 'Ingestions',
    action: create,
    noun: ['ingestion', 'ingestions'],
    rows: INGESTIONS,
    columns: COLUMNS,
    rowKey: (row) => row.name,
    filterText: (row) => `${row.name} ${row.connection} ${row.target}`,
    filterPlaceholder: 'Filter by name, connection or target',
    initialSort: { column: 0, direction: 'ascending' },
    empty: (
      <EmptyState title="No ingestions" action={create}>
        An ingestion copies data from a connection into a namespace.
      </EmptyState>
    ),
  },
})

/** Sorted by name; Name, Connection and Last run at sort, and the filter searches three columns. */
export const Ingestions = meta.story()

/** Nothing yet: the empty state replaces the filter and the table. */
export const Empty = meta.story({ args: { rows: [] } })

/** After a create: the success banner stays until it is dismissed. */
export const AfterCreate = meta.story({
  args: {
    banner: (
      <Banner tone="ok" role="status" className="mb-0" onDismiss={() => {}}>
        Created ingestion <strong>shop_orders</strong>. Run it now, or add it to a job.
      </Banner>
    ),
  },
})

/** A page with two kinds of object: each tab is a route with a list of its own. */
export const WithTabs = meta.story({
  args: {
    tabs: [
      {
        label: 'Ingestions',
        to: '/p/$project/ingestions',
        params: { project: 'sales-analytics' },
        count: INGESTIONS.length,
      },
      {
        label: 'Jobs',
        to: '/p/$project/jobs',
        params: { project: 'sales-analytics' },
        count: 2,
      },
    ],
  },
})
