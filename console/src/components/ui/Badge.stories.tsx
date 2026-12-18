import preview from '#.storybook/preview'
import { Badge } from './Badge'

const meta = preview.meta({
  component: Badge,
  args: { tone: 'neutral', children: 'disabled' },
})

export const Neutral = meta.story()

export const Ok = meta.story({ args: { tone: 'ok', children: 'active' } })

export const Info = meta.story({ args: { tone: 'info', children: 'provisioning' } })

export const Warn = meta.story({ args: { tone: 'warn', children: 'invited' } })

export const Fail = meta.story({ args: { tone: 'fail', children: 'failed' } })
