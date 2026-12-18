import preview from '#.storybook/preview'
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
