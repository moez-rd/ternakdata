import preview from '#.storybook/preview'
import { useState } from 'react'
import { cn } from '@/lib/cn'
import { Field } from './Field'
import { Input } from './Input'
import { PATH_PART, PathControl } from './PathControl'
import { Select } from './Select'

function Destination({ error }: { error?: string }) {
  const [catalog, setCatalog] = useState('raw')
  return (
    <Field
      label="Catalog / Namespace"
      hint="A new namespace is created on the first run."
      error={error}
    >
      <PathControl>
        <Select
          aria-label="Catalog"
          className={PATH_PART}
          value={catalog}
          onValueChange={setCatalog}
          options={[
            { value: 'raw', label: 'Raw' },
            { value: 'mart', label: 'Mart' },
          ]}
        />
        <Input className={cn(PATH_PART, 'w-full')} defaultValue="shop" />
      </PathControl>
    </Field>
  )
}

const meta = preview.meta({ render: () => <Destination /> })

export const Default = meta.story()

export const WithError = meta.story({ render: () => <Destination error="Enter the namespace." /> })
