import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState, type ComponentType } from 'react'
import type { Job, Run } from '@/api/client'
import { jobsQuery } from '@/features/jobs/api'
import { TargetRunsTable } from './TargetRunsTable'

const PROJECT = 'sales-analytics'
const JOB_ID = '01a289c9-0000-7000-8000-00000000j0b1'

function makeRun(change: Partial<Run>): Run {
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

/** The run as the API gives it to who may not see its details. */
function hideDetails(run: Run): Run {
  return { ...run, details_visible: false, parameters: {}, result: null, error: null }
}

const INGESTION_RUNS: Run[] = [
  makeRun({
    id: '01a289c9-92a9-7153-aefa-00000000b001',
    status: 'running',
    finished_at: null,
    started_by: { display_name: 'Budi Santoso', email: 'budi@example.com', name: null },
    parameters: { tables: ['orders', 'customers'], full_refresh: true },
  }),
  makeRun({
    id: '01a289c9-92a9-7153-aefa-00000000b002',
    job_id: JOB_ID,
    cause: 'schedule',
    result: {
      tables: [
        { name: 'orders', rows: 12408 },
        { name: 'customers', rows: 540 },
      ],
    },
  }),
  makeRun({
    id: '01a289c9-92a9-7153-aefa-00000000b003',
    status: 'failed',
    job_id: JOB_ID,
    cause: 'retry',
    attempt: 2,
    error: 'Connection refused by shop-db.internal:5432',
  }),
]

const TRANSFORMATION_RUNS: Run[] = [
  makeRun({
    id: '01a289c9-92a9-7153-aefa-00000000c001',
    target: { kind: 'transformation', id: 'marts', display_name: 'marts' },
    started_by: { display_name: 'Ayu Pratama', email: 'ayu@example.com', name: null },
    parameters: { command: 'build', select: ['tag:daily'], full_refresh: false },
    commit: '9f8e7d6c5b4a3210',
    result: {
      commit: '9f8e7d6c5b4a3210',
      nodes: [
        { name: 'fct_orders', kind: 'model', status: 'success', seconds: 12.4, relation: 'main.mart.fct_orders', message: null },
        { name: 'not_null_fct_orders_id', kind: 'test', status: 'success', seconds: 1.1, relation: null, message: null },
      ],
    },
  }),
  makeRun({
    id: '01a289c9-92a9-7153-aefa-00000000c002',
    target: { kind: 'transformation', id: 'marts', display_name: 'marts' },
    status: 'queued',
    started_at: null,
    finished_at: null,
    job_id: JOB_ID,
    cause: 'retry',
    attempt: 2,
    not_before: '2026-12-18T10:45:00Z',
    parameters: { command: 'build' },
  }),
]

const SCRIPT = {
  target: { kind: 'script', id: JOB_ID, display_name: 'Nightly sync' },
  job_id: JOB_ID,
  parameters: [],
  main_file: 'daily_report.ipynb',
} satisfies Partial<Run>

const SCRIPT_RUNS: Run[] = [
  makeRun({
    ...SCRIPT,
    id: '01a289c9-92a9-7153-aefa-00000000d001',
    status: 'running',
    finished_at: null,
    code_version: 3,
    cause: 'schedule',
  }),
  makeRun({
    ...SCRIPT,
    id: '01a289c9-92a9-7153-aefa-00000000d002',
    started_by: { display_name: 'Ayu Pratama', email: 'ayu@example.com', name: null },
    code_version: 2,
    parameters: [{ name: 'days', type: 'integer', value: 30 }],
  }),
  makeRun({
    ...SCRIPT,
    id: '01a289c9-92a9-7153-aefa-00000000d003',
    commit: '9f8e7d6c5b4a3210',
    result: { commit: '9f8e7d6c5b4a3210', nodes: [] },
  }),
]

function withJobs(Story: ComponentType) {
  const [client] = useState(() => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(jobsQuery(PROJECT).queryKey, [
      { id: JOB_ID, display_name: 'Nightly sync' } as Job,
    ])
    return queryClient
  })
  return (
    <QueryClientProvider client={client}>
      <Story />
    </QueryClientProvider>
  )
}

const meta = preview.meta({
  title: 'Features/Runs/Target runs table',
  component: TargetRunsTable,
  decorators: [withJobs, withRouter(`/p/${PROJECT}/ingestions/shop_orders/runs`)],
  args: {
    project: PROJECT,
    kind: 'ingestion',
    runs: INGESTION_RUNS,
    isPending: false,
    error: null,
    onCancel: () => {},
    cancelling: false,
    cancelError: null,
  },
})

export const IngestionRuns = meta.story()

export const TransformationRuns = meta.story({
  args: {
    kind: 'transformation',
    runs: TRANSFORMATION_RUNS,
  },
})

export const JobRuns = meta.story({
  args: {
    kind: 'job',
    runs: [INGESTION_RUNS[1], TRANSFORMATION_RUNS[0]],
  },
})

/** On the page of a job with a notebook of its own. */
export const ScriptRuns = meta.story({
  args: {
    kind: 'script',
    runs: SCRIPT_RUNS,
  },
})

/** The same, to a member who may not use the account the runs run as. */
export const ScriptRunsHidden = meta.story({
  args: {
    kind: 'script',
    runs: SCRIPT_RUNS.map(hideDetails),
  },
})

/** To a member who may not use the account the runs run as. */
export const DetailsHidden = meta.story({
  args: {
    runs: INGESTION_RUNS.map(hideDetails),
  },
})

export const Empty = meta.story({
  args: {
    runs: [],
  },
})
