import preview from '#.storybook/preview'
import { Field, FieldDescription, FieldInput, FieldLabel } from './Field'

const meta = preview.meta({
  component: Field,
  render: (args) => (
    <Field {...args}>
      <FieldLabel>Display name</FieldLabel>
      <FieldInput defaultValue="Sales warehouse" />
      <FieldDescription>Shown in the sidebar and in shared links.</FieldDescription>
    </Field>
  ),
})

export const Default = meta.story()

export const Disabled = meta.story({ args: { disabled: true } })
