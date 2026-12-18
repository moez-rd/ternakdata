import preview from '#.storybook/preview'
import { Notice } from './Notice'

const meta = preview.meta({
  component: Notice,
  args: { children: 'The next run reloads every row, because the schema changed.' },
})

export const Plain = meta.story()

export const WithIcon = meta.story({ args: { icon: 'warning' } })
