import preview from '#.storybook/preview'
import { Input, Textarea } from './Input'

const meta = preview.meta({
  component: Input,
  args: { 'aria-label': 'Name', defaultValue: 'Sales warehouse' },
})

export const Default = meta.story()

export const Placeholder = meta.story({ args: { defaultValue: '', placeholder: 'landing/shop' } })

export const Invalid = meta.story({ args: { 'aria-invalid': true } })

export const Disabled = meta.story({ args: { disabled: true } })

export const Lines = meta.story({
  render: () => <Textarea aria-label="Description" rows={3} defaultValue="Orders of the shop." />,
})
