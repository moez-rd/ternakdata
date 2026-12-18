import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { QueryClient, QueryClientProvider, useMutation } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { ComponentType } from 'react'
import type { RunStatus } from '@/api/client'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/Button'
import { MenuItem } from '@/components/ui/Menu'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import type { TabLink } from '@/components/ui/Tabs'
import { DetailPage } from './DetailPage'

const PARAMS = { project: 'sales-analytics', ingestion: 'shop_orders' }

// The Runs and Settings routes come with the pipeline pages (TD-38).
const TABS: TabLink[] = [
  { label: 'Overview', to: '/p/$project/ingestions/$ingestion', params: PARAMS },
  { label: 'Runs', to: '/p/$project/ingestions/$ingestion/runs' as TabLink['to'], params: PARAMS, count: 24 },
  { label: 'Settings', to: '/p/$project/ingestions/$ingestion/settings' as TabLink['to'], params: PARAMS },
]

const RUNS: { id: string; status: RunStatus; started: string; duration: string; rows: string; by: string }[] = [
  { id: '7f3a21c', status: 'running', started: 'Today 10:42', duration: '2m 10s', rows: '-', by: 'Job nightly-sync' },
  { id: 'c19e0b4', status: 'succeeded', started: 'Yesterday 23:10', duration: '1m 54s', rows: '12,408', by: 'Job nightly-sync' },
  { id: 'a8d2f60', status: 'failed', started: 'Mon 23:10', duration: '0m 12s', rows: '-', by: 'Job nightly-sync' },
  { id: '5b77e93', status: 'succeeded', started: 'Mon 16:31', duration: '9m 02s', rows: '1,284,910', by: 'Budi Santoso, full refresh' },
]

/** Delete needs a mutation; this one only waits. */
function withQueryClient(Story: ComponentType) {
  return (
    <QueryClientProvider client={new QueryClient()}>
      <Story />
    </QueryClientProvider>
  )
}

function Ingestion() {
  const remove = useMutation<void, Error, string>({ mutationFn: async () => {} })
  return (
    <DetailPage
      breadcrumb={[
        { label: 'sales-analytics', to: '/p/$project', params: PARAMS },
        { label: 'Ingestions', to: '/p/$project/ingestions', params: PARAMS },
        { label: 'shop_orders' },
      ]}
      title="shop_orders"
      badge={<StatusBadge status="running" />}
      summary={
        <>
          Copies <code>orders</code> and <code>order_items</code> from <Link to="/p/$project/connections" params={PARAMS}>shop_db</Link> into{' '}
          <code>main.raw.shop</code>, incrementally by <code>updated_at</code>.
        </>
      }
      action={
        <Button type="button">
          <Icon name="play" />
          Run
        </Button>
      }
      menu={
        <>
          <MenuItem>
            <Icon name="refresh" />
            Run full refresh
          </MenuItem>
          <MenuItem>
            <Icon name="copy" />
            Duplicate
          </MenuItem>
        </>
      }
      remove={{
        noun: 'ingestion',
        slug: 'shop_orders',
        remove,
        onDeleted: () => {},
        children: 'Its runs are deleted too. The tables it loaded stay in main.raw.shop.',
      }}
      kind="Ingestion"
      tabs={TABS}
    >
      <Table className="min-w-[40rem]">
        <TableHead>
          <TableRow>
            {['Run', 'Status', 'Started', 'Duration', 'Rows', 'Started by'].map((header) => (
              <TableColumnHeader key={header}>{header}</TableColumnHeader>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {RUNS.map((run) => (
            <TableRow key={run.id}>
              <TableRowHeader mono>{run.id}</TableRowHeader>
              <TableCell>
                <StatusBadge status={run.status} />
              </TableCell>
              <TableCell>{run.started}</TableCell>
              <TableCell mono>{run.duration}</TableCell>
              <TableCell mono>{run.rows}</TableCell>
              <TableCell>{run.by}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <p className="text-sm text-muted">The latest 20 runs.</p>
    </DetailPage>
  )
}

const meta = preview.meta({
  decorators: [withQueryClient, withRouter('/p/sales-analytics/ingestions/shop_orders/runs')],
  parameters: { layout: 'fullscreen' },
  render: () => <Ingestion />,
})

/** An ingestion on its Runs tab: the tab is chosen by the address, so it can be linked. */
export const RunsTab = meta.story()
