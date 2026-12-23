import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState, type ComponentType } from 'react'
import type { Job, Run } from '@/api/client'
import { StatusBadge } from '@/components/StatusBadge'
import { Table, TableBody, TableCell, TableColumnHeader, TableHead, TableRow, TableRowHeader } from '@/components/ui/Table'
import { jobsQuery } from '@/features/jobs/api'
import { RunStartedBy, RunTarget } from './RunLinks'
import { runDuration, runMode, runName } from './runs'

const PROJECT = 'sales-analytics'
const JOB_ID = '01a289c9-0000-7000-8000-00000000j0b1'

function run(change: Partial<Run>): Run {
  return {
    id: '01a289c9-92a9-7153-aefa-2b2f64a6353c',
    target: { kind: 'ingestion', id: 'shop_orders', display_name: 'shop_orders' },
    status: 'succeeded',
    job_id: null,
    cause: 'manual',
    cause_run_id: null,
    code_version: null,
    commit: null,
    main_file: null,
    started_by: null,
    run_as: { id: '9a2342696cb8', name: 'etl', enabled: true },
    attempt: 1,
    not_before: null,
    parameters: { full_refresh: false },
    result: null,
    error: null,
    created_at: '2026-12-18T10:40:00Z',
    started_at: '2026-12-18T10:40:05Z',
    finished_at: '2026-12-18T10:42:15Z',
    cancel_requested_at: null,
    details_visible: true,
    ...change,
  }
}

const RUNS: Run[] = [
  run({
    id: '01a289c9-92a9-7153-aefa-00000000a001',
    status: 'running',
    finished_at: null,
    started_by: { display_name: 'Budi Santoso', email: 'budi@example.com', name: null },
    parameters: { tables: ['orders', 'customers'], full_refresh: true },
  }),
  run({ id: '01a289c9-92a9-7153-aefa-00000000a002', job_id: JOB_ID, cause: 'schedule' }),
  run({
    id: '01a289c9-92a9-7153-aefa-00000000a003',
    status: 'failed',
    job_id: JOB_ID,
    cause: 'retry',
    attempt: 2,
    target: { kind: 'transformation', id: 'marts', display_name: 'marts' },
    parameters: { command: 'build', select: ['tag:daily'] },
  }),
  run({
    id: '01a289c9-92a9-7153-aefa-00000000a004',
    job_id: JOB_ID,
    started_by: { display_name: null, email: null, name: 'airflow' },
  }),
  run({
    id: '01a289c9-92a9-7153-aefa-00000000a006',
    job_id: JOB_ID,
    cause: 'schedule',
    target: { kind: 'script', id: JOB_ID, display_name: 'Nightly sync' },
    main_file: 'nightly.py',
    parameters: [{ name: 'day', type: 'date', value: '2026-12-31' }],
  }),
  run({ id: '01a289c9-92a9-7153-aefa-00000000a005', status: 'queued', started_at: null, finished_at: null }),
]

/** The jobs the cells name, as if read already. */
function withJobs(Story: ComponentType) {
  const [client] = useState(() => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(jobsQuery(PROJECT).queryKey, [{ id: JOB_ID, display_name: 'Nightly sync' } as Job])
    return queryClient
  })
  return (
    <QueryClientProvider client={client}>
      <Story />
    </QueryClientProvider>
  )
}

/** The cells of a run row on Monitoring › Runs and in a run page's header. */
function RunRows() {
  return (
    <Table>
      <TableHead>
        <TableRow>
          {['Run', 'Target', 'Status', 'Duration', 'Mode', 'Started by'].map((header) => (
            <TableColumnHeader key={header}>{header}</TableColumnHeader>
          ))}
        </TableRow>
      </TableHead>
      <TableBody>
        {RUNS.map((each) => (
          <TableRow key={each.id}>
            <TableRowHeader className="tabular-nums">{runName(each)}</TableRowHeader>
            <TableCell>
              <RunTarget project={PROJECT} run={each} />
            </TableCell>
            <TableCell>
              <StatusBadge status={each.status} />
            </TableCell>
            <TableCell className="whitespace-nowrap tabular-nums">{runDuration(each, '2026-12-18T10:43:00Z') || '-'}</TableCell>
            <TableCell>{runMode(each)}</TableCell>
            <TableCell>
              <RunStartedBy project={PROJECT} run={each} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

const meta = preview.meta({
  title: 'Features/Runs/Run cells',
  component: RunRows,
  decorators: [withJobs, withRouter(`/p/${PROJECT}/runs`)],
})

/** Run now by a person, a job's schedule, a job's retry, Run now on a job by a service
 * account, a job's script, and a run still queued. */
export const Kinds = meta.story()
