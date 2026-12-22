import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import type { AttentionItem } from './attention'
import { NeedsAttention, OverviewShortcuts } from './ProjectOverview'

const PROJECT = 'sales-analytics'

const ITEMS: AttentionItem[] = [
  { kind: 'catalog', id: 'staging', name: 'staging', reason: 'The catalog is not ready', status: 'failed' },
  { kind: 'ingestion', id: 'payments_api', name: 'payments_api', reason: 'Failed 3 times in a row', status: 'failed' },
  {
    kind: 'transformation',
    id: 'churn_features', name: 'churn_features',
    reason: 'Code changed since version 3',
    status: 'unpublished',
  },
]

function Demo({
  items,
  isPending,
  error,
}: {
  items: AttentionItem[]
  isPending: boolean
  error: unknown
}) {
  return (
    <div className="mx-auto flex max-w-[48rem] flex-col gap-8 p-6">
      <OverviewShortcuts project={PROJECT} />
      <NeedsAttention project={PROJECT} items={items} isPending={isPending} error={error} />
    </div>
  )
}

const meta = preview.meta({
  title: 'Features/Projects/Overview',
  component: Demo,
  decorators: [withRouter(`/p/${PROJECT}`)],
  parameters: { layout: 'fullscreen' },
  args: { items: ITEMS, isPending: false, error: null },
})

export const WithProblems = meta.story()

export const AllWell = meta.story({ args: { items: [] } })

export const Loading = meta.story({ args: { items: [], isPending: true } })

export const NotRead = meta.story({ args: { items: [], error: new Error('Not Found') } })
