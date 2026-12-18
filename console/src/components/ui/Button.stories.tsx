import preview from '#.storybook/preview'
import { Icon } from '@/components/Icon'
import { Button } from './Button'

const meta = preview.meta({
  component: Button,
  args: { children: 'Save' },
})

export const Primary = meta.story()

export const Quiet = meta.story({ args: { variant: 'quiet', children: 'Cancel' } })

export const Danger = meta.story({ args: { variant: 'danger', children: 'Delete' } })

export const Link = meta.story({ args: { variant: 'link', children: 'View runs' } })

export const Disabled = meta.story({ args: { disabled: true } })

export const Small = meta.story({ args: { variant: 'quiet', size: 'sm', children: 'Copy path' } })

export const IconOnly = meta.story({
  args: { variant: 'quiet', iconOnly: true, 'aria-label': 'Refresh', children: <Icon name="refresh" /> },
})

export const IconOnlySmall = meta.story({
  args: { variant: 'quiet', iconOnly: true, size: 'sm', 'aria-label': 'Close', children: <Icon name="close" /> },
})
