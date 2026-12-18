import preview from '#.storybook/preview'
import { useState } from 'react'
import { RadioGroup, RadioItem } from './RadioGroup'

const meta = preview.meta({
  component: RadioGroup,
  args: { value: 'incremental', onValueChange: () => {}, children: null },
  render: function Render(args) {
    const [value, setValue] = useState(args.value)
    return (
      <RadioGroup {...args} value={value} onValueChange={setValue}>
        <RadioItem value="incremental">Incremental</RadioItem>
        <RadioItem value="full">Full refresh</RadioItem>
      </RadioGroup>
    )
  },
})

export const Default = meta.story()

export const Disabled = meta.story({ args: { disabled: true } })
