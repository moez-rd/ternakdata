import preview from '#.storybook/preview'
import { useState } from 'react'
import { Checkbox } from './Checkbox'

const meta = preview.meta({
  component: Checkbox,
  args: { checked: true, onCheckedChange: () => {}, children: 'Full refresh' },
  render: function Render(args) {
    const [checked, setChecked] = useState(args.checked)
    return <Checkbox {...args} checked={checked} onCheckedChange={setChecked} />
  },
})

export const Checked = meta.story()

export const Unchecked = meta.story({ args: { checked: false } })

export const Disabled = meta.story({ args: { disabled: true } })
