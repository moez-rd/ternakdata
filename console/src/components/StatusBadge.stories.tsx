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
