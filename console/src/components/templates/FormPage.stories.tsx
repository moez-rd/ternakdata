import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { useState } from 'react'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Field, FieldRow, Fieldset } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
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
        <Field label="Kind">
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
        <Field label="Name" hint="Lowercase letters, digits and underscores. Ingestions show it.">
          <Input defaultValue="shop_db" />
        </Field>
      </FormSection>
      <FormSection title="Server">
        <FieldRow className="sm:grid-cols-[3fr_1fr]">
          <Field label="Host">
            <Input defaultValue="shop-db.internal" />
          </Field>
          <Field label="Port">
            <Input defaultValue="5432" inputMode="numeric" />
          </Field>
        </FieldRow>
        <Field label="Password" hint="Kept encrypted. Nobody can read it back, including you.">
          <Input type="password" defaultValue="correct-horse" autoComplete="off" />
        </Field>
        <Fieldset legend="TLS" className="gap-2">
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

const STEPS = [
  { label: 'Source', value: 'Shop DB' },
  { label: 'Data', value: '4 tables' },
  { label: 'Destination' },
  { label: 'Review' },
]

function CreateIngestion() {
  const [current, setCurrent] = useState(2)
  return (
    <FormPage
      breadcrumb={[
        { label: 'sales-analytics', to: '/p/$project', params: PARAMS },
        { label: 'Ingestions', to: '/p/$project/ingestions', params: PARAMS },
        { label: 'Create' },
      ]}
      title="Create ingestion"
      submitLabel="Create ingestion"
      onSubmit={() => {}}
      cancel={{ to: '/p/$project/ingestions', params: PARAMS }}
      steps={{ items: STEPS, current, onGo: setCurrent }}
    >
      <FormSection title={STEPS[current].label}>
        <Field label="Namespace">
          <Input required />
        </Field>
      </FormSection>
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

/** One step at a time. Next with an empty field says what is missing, under it. */
export const Steps = meta.story({ render: () => <CreateIngestion /> })

/** After "Check connection" succeeded. */
export const Checked = meta.story({ render: () => <CreateConnection checked /> })
