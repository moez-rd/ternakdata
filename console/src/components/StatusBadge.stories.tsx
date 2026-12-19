import preview from '#.storybook/preview'
import { StatusBadge } from './StatusBadge'

const meta = preview.meta({
  component: StatusBadge,
  args: { status: 'succeeded' },
})

export const Succeeded = meta.story()

export const Running = meta.story({ args: { status: 'running' } })

export const Failed = meta.story({ args: { status: 'failed' } })

export const Cancelled = meta.story({ args: { status: 'cancelled' } })

/** Every status, one per tone group: ok, info, warn, fail, neutral. */
export const AllStatuses = meta.story({
  render: () => (
    <div className="flex flex-wrap gap-2">
      {(
        [
          'succeeded',
          'ready',
          'running',
          'building',
          'provisioning',
          'warn',
          'failed',
          'queued',
          'skipped',
          'cancelled',
        ] as const
      ).map((status) => (
        <StatusBadge key={status} status={status} />
      ))}
    </div>
  ),
})
