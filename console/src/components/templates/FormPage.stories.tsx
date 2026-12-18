import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { useState } from 'react'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Field, FieldDescription, FieldInput, FieldLabel, Fieldset, FieldsetLegend } from '@/components/ui/Field'
import { RadioGroup, RadioItem } from '@/components/ui/RadioGroup'
import { Select } from '@/components/ui/Select'
import { FormPage, FormSection } from './FormPage'

const PARAMS = { project: 'sales-analytics' }

function CreateConnection({ checked }: { checked: boolean }) {
  const [kind, setKind] = useState('postgres')
  const [tls, setTls] = useState('required')
  return (
    <FormPage
      breadcrumb={[
        { label: 'sales-analytics', to: '/p/$project', params: PARAMS },
        { label: 'Connections', to: '/p/$project/connections', params: PARAMS },
        { label: 'Create' },
      ]}
      title="Create connection"
      submitLabel="Create connection"
      onSubmit={(event) => event.preventDefault()}
      cancel={{ to: '/p/$project/connections', params: PARAMS }}
      extraActions={
        <Button type="button" variant="quiet">
          Check connection
        </Button>
      }
    >
      <FormSection title="General">
        <Field>
          <FieldLabel>Kind</FieldLabel>
          <Select
            value={kind}
            onValueChange={setKind}
            aria-label="Kind"
            options={[
              { value: 'postgres', label: 'PostgreSQL' },
              { value: 'rest_api', label: 'REST API' },
              { value: 's3', label: 'S3-compatible storage' },
            ]}
          />
        </Field>
        <Field>
          <FieldLabel>Name</FieldLabel>
          <FieldInput defaultValue="shop_db" />
          <FieldDescription>Lowercase letters, digits and underscores. Ingestions show it.</FieldDescription>
        </Field>
      </FormSection>
      <FormSection title="Server">
        <div className="grid grid-cols-4 gap-4 [&>*]:m-0 [&>*]:max-w-none">
          <Field className="col-span-3">
            <FieldLabel>Host</FieldLabel>
            <FieldInput defaultValue="shop-db.internal" />
          </Field>
          <Field>
            <FieldLabel>Port</FieldLabel>
            <FieldInput defaultValue="5432" inputMode="numeric" />
          </Field>
        </div>
        <Field>
          <FieldLabel>Password</FieldLabel>
          <FieldInput type="password" defaultValue="correct-horse" autoComplete="off" />
          <FieldDescription>Kept encrypted. Nobody can read it back, including you.</FieldDescription>
        </Field>
        <Fieldset>
          <FieldsetLegend>TLS</FieldsetLegend>
          <RadioGroup value={tls} onValueChange={setTls}>
            <RadioItem value="required">Required</RadioItem>
            <RadioItem value="preferred">Preferred, falls back to plain</RadioItem>
          </RadioGroup>
        </Fieldset>
      </FormSection>
      {checked && (
        <Banner tone="ok" role="status" className="mb-0">
          Connected as <code>ternakdata_reader</code>: 42 tables readable.
        </Banner>
      )}
    </FormPage>
  )
}

const meta = preview.meta({
  decorators: [withRouter('/p/sales-analytics/connections/new')],
  parameters: { layout: 'fullscreen' },
  render: () => <CreateConnection checked={false} />,
})

/** Two sections in cards, then Cancel, an extra action and "Create connection". */
export const CreateConnectionPage = meta.story()

/** After "Check connection" succeeded. */
export const Checked = meta.story({ render: () => <CreateConnection checked /> })
