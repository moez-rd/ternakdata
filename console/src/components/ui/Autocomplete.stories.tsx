import preview from '#.storybook/preview'
import { useState } from 'react'
import { Autocomplete } from './Autocomplete'
import { Field } from './Field'

function Example({ initial = '', disabled }: { initial?: string; disabled?: boolean }) {
  const [value, setValue] = useState(initial)
  return (
    <Field label="Namespace" hint="Pick one, or type the name of one to come." className="w-72">
      <Autocomplete
        items={['shop_raw', 'shop_staging', 'shop_mart', 'ops']}
        value={value}
        onValueChange={setValue}
        disabled={disabled}
      />
    </Field>
  )
}

const meta = preview.meta({
  render: () => <Example />,
})

/** Suggests as you type; the text need not be one of the suggestions. */
export const Default = meta.story()

export const Filled = meta.story({ render: () => <Example initial="shop_raw" /> })

export const Disabled = meta.story({ render: () => <Example disabled /> })
