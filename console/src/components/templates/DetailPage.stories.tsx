import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { QueryClient, QueryClientProvider, useMutation } from '@tanstack/react-query'
import type { ComponentType } from 'react'
import type { RunStatus } from '@/api/client'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/Button'
import { MenuItem } from '@/components/ui/Menu'
import { Properties, Property } from '@/components/ui/Properties'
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
import { AsideSection, DetailPage } from './DetailPage'

const PARAMS = { project: 'sales-analytics', ingestion: 'shop_orders' }

const TABS: TabLink[] = [
  { label: 'Overview', to: '/p/$project/ingestions/$ingestion', params: PARAMS },
  { label: 'Runs', to: '/p/$project/ingestions/$ingestion/runs', params: PARAMS, count: 24 },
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

function Ingestion({ overview = false }: { overview?: boolean }) {
  const remove = useMutation<void, Error, string>({ mutationFn: async () => {} })
  return (
    <DetailPage
      breadcrumb={[
        { label: 'sales-analytics', to: '/p/$project', params: PARAMS },
        { label: 'Ingestions', to: '/p/$project/ingestions', params: PARAMS },
        { label: 'shop_orders' },
      ]}
      title="shop_orders"
      edit={{ to: '/p/$project/ingestions/$ingestion/edit', params: PARAMS }}
      aside={
        overview && (
          <>
            <AsideSection title="Status">
              <Properties>
                <Property label="Last run" note="Took 1 min 54 s">
                  <StatusBadge status="succeeded" />
                </Property>
                <Property label="Next run">Today 23:10</Property>
              </Properties>
            </AsideSection>
            <AsideSection title="About">
              <Properties>
                <Property label="Created">3 Nov 2026, 09:14</Property>
                <Property label="Updated">18 Dec 2026, 16:40</Property>
              </Properties>
            </AsideSection>
          </>
        )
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
        name: 'shop_orders',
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
              <TableRowHeader>{run.id}</TableRowHeader>
              <TableCell>
                <StatusBadge status={run.status} />
              </TableCell>
              <TableCell>{run.started}</TableCell>
              <TableCell>{run.duration}</TableCell>
              <TableCell>{run.rows}</TableCell>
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

/** The Overview tab has a bar on the right with the object's status and dates. */
export const OverviewTab = meta.story({
  decorators: [withRouter('/p/sales-analytics/ingestions/shop_orders')],
  render: () => <Ingestion overview />,
})
