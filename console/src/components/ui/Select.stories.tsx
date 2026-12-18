import preview from '#.storybook/preview'
import { useState } from 'react'
import { Select } from './Select'

const SCHEDULES = [
  { value: 'hourly', label: 'Hourly' },
  { value: 'daily', label: 'Daily' },
  { value: 'weekly', label: 'Weekly' },
] as const

type Schedule = (typeof SCHEDULES)[number]['value']

const meta = preview.meta({
  component: Select<Schedule>,
  args: {
    value: 'daily',
    onValueChange: () => {},
    options: SCHEDULES,
    'aria-label': 'Schedule',
  },
  // Keeps the picked value, as the console's forms do.
  render: function Render(args) {
    const [value, setValue] = useState(args.value)
    return <Select {...args} value={value} onValueChange={setValue} />
  },
})

export const Default = meta.story()

export const Disabled = meta.story({ args: { disabled: true } })

export const Small = meta.story({ args: { size: 'sm' } })

export const Placeholder = meta.story({
  args: { value: '' as Schedule, placeholder: 'Choose a schedule' },
})
