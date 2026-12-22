import preview from '#.storybook/preview'
import { Field, FieldRow } from './Field'
import { Input, Textarea } from './Input'

const meta = preview.meta({
  component: Field,
  args: {
    label: 'Display name',
    hint: 'Shown in the sidebar and in shared links.',
    children: <Input defaultValue="Sales warehouse" />,
  },
})

export const Default = meta.story()

export const Optional = meta.story({
  args: { label: 'Description', hint: undefined, optional: true, children: <Textarea rows={3} /> },
})

/** After a submit that the API or the browser refused. */
export const WithError = meta.story({
  args: { error: "Another connection is named 'Sales warehouse': choose another name" },
})

export const Disabled = meta.story({ args: { disabled: true } })

export const Row = meta.story({
  render: () => (
    <FieldRow className="sm:grid-cols-[3fr_1fr]">
      <Field label="Host">
        <Input defaultValue="shop-db.internal" />
      </Field>
      <Field label="Port">
        <Input type="number" defaultValue={5432} />
      </Field>
    </FieldRow>
  ),
})
