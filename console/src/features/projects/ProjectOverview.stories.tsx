import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState, type ComponentType } from 'react'
import type { Job, Run } from '@/api/client'
import { jobsQuery } from '@/features/jobs/api'
import { LatestRuns, OverviewCounts, type OverviewCountValues } from './ProjectOverview'

const PROJECT = 'sales-analytics'
const JOB_ID = '01a289c9-0000-7000-8000-00000000j0b1'

function makeRun(change: Partial<Run>): Run {
  return {
    id: '01a289c9-92a9-7153-aefa-2b2f64a6353c',
    target: { kind: 'ingestion', slug: 'shop_orders' },
    status: 'succeeded',
    job_id: null,
    cause: 'manual',
    cause_run_id: null,
    code_version: null,
    started_by: null,
    attempt: 1,
    not_before: null,
    parameters: { full_refresh: false },
    result: null,
    error: null,
    created_at: '2026-12-18T10:40:00Z',
    started_at: '2026-12-18T10:40:05Z',
    finished_at: '2026-12-18T10:42:15Z',
    cancel_requested_at: null,
    ...change,
  }
}

const RUNS: Run[] = [
  makeRun({
    id: '01a289c9-92a9-7153-aefa-00000000d001',
    status: 'running',
    finished_at: null,
    started_by: { display_name: 'Budi Santoso', email: 'budi@example.com', name: null },
  }),
  makeRun({
    id: '01a289c9-92a9-7153-aefa-00000000d002',
    target: { kind: 'transformation', slug: 'marts' },
    job_id: JOB_ID,
    cause: 'after',
  }),
  makeRun({
    id: '01a289c9-92a9-7153-aefa-00000000d003',
    status: 'failed',
    job_id: JOB_ID,
    cause: 'retry',
    attempt: 2,
  }),
]

const COUNTS: OverviewCountValues = {
  catalogs: 2,
  connections: 3,
  ingestions: 6,
  transformations: 2,
  jobs: 4,
  shares: 1,
}

function withJobs(Story: ComponentType) {
  const [client] = useState(() => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(jobsQuery(PROJECT).queryKey, [
      { id: JOB_ID, slug: 'nightly', display_name: 'Nightly sync' } as Job,
    ])
    return queryClient
  })
  return (
    <QueryClientProvider client={client}>
      <Story />
    </QueryClientProvider>
  )
}

function Demo({
  counts,
  runs,
  isPending,
}: {
  counts: OverviewCountValues
  runs: Run[] | undefined
  isPending: boolean
}) {
  return (
    <div className="flex flex-col gap-6 p-6">
      <OverviewCounts project={PROJECT} counts={counts} />
      <LatestRuns project={PROJECT} runs={runs} isPending={isPending} error={null} />
    </div>
  )
}

const meta = preview.meta({
  title: 'Features/Projects/Overview',
  component: Demo,
  decorators: [withJobs, withRouter(`/p/${PROJECT}`)],
  parameters: { layout: 'fullscreen' },
  args: {
    counts: COUNTS,
    runs: RUNS,
    isPending: false,
  },
})

export const ActiveWithRuns = meta.story()

export const Empty = meta.story({
  args: {
    counts: { catalogs: 0, connections: 0, ingestions: 0, transformations: 0, jobs: 0, shares: 0 },
    runs: [],
  },
})

export const Loading = meta.story({
  args: {
    counts: {
      catalogs: undefined,
      connections: undefined,
      ingestions: undefined,
      transformations: undefined,
      jobs: undefined,
      shares: undefined,
    },
    runs: undefined,
    isPending: true,
  },
})
