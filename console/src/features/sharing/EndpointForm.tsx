import { FormSection } from '@/components/templates/FormPage'
import { Button } from '@/components/ui/Button'
import { Field, Fieldset } from '@/components/ui/Field'
import { Input, Textarea } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { RunAsField } from '@/features/service-accounts/RunAs'
import { PARAMETER_TYPES } from '@/features/sharing/endpoints'
import type { EndpointFormState } from '@/features/sharing/useEndpointForm'

const MAX_ROWS = 10_000

/**
 * The FormSection cards for creating or editing a query endpoint. Its display name has a form
 * of its own, so edit mode leaves it out. Load serviceAccountsQuery in the loader first.
 */
export function EndpointFormSections({
  project,
  form,
  catalogs,
}: {
  project: string
  form: EndpointFormState
  /** The project's active catalogs, to show how to name tables. */
  catalogs: string[]
}) {
  const {
    isEditing,
    displayName,
    setDisplayName,
    description,
    setDescription,
    runAs,
    setRunAs,
    sql,
    setSql,
    parameters,
    setParameters,
    maxRows,
    setMaxRows,
    missing,
    change,
  } = form

  return (
    <>
      <FormSection title="General">
        {!isEditing && (
          <Field label="Display name">
            <Input
              required
              maxLength={100}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </Field>
        )}
        <Field label="Description" optional hint="For its consumers: what it returns, and for what.">
          <Textarea
            rows={2}
            maxLength={2000}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </Field>
      </FormSection>

      <FormSection title="Query">
        <Field
          label="SQL"
          hint={
            <>
              One Spark SQL query that reads data, naming tables in full (
              <code>catalog.namespace.table</code>
              {catalogs.length > 0 && (
                <>
                  , with{' '}
                  {catalogs.map((catalog, index) => (
                    <span key={catalog}>
                      {index > 0 && ', '}
                      <code>{catalog}</code>
                    </span>
                  ))}{' '}
                  as the catalog
                </>
              )}
              ). Write <code>:name</code> for each value a caller gives: it is bound as a value,
              never pasted into the SQL.
            </>
          }
        >
          <Textarea
            className="resize-y font-mono text-code"
            required
            rows={8}
            spellCheck={false}
            value={sql}
            placeholder={`SELECT * FROM ${catalogs[0] ?? 'catalog'}.namespace.table WHERE id = :id`}
            onChange={(event) => setSql(event.target.value)}
          />
        </Field>
        <Fieldset legend="Parameters">
          {parameters.length === 0 && (
            <p className="text-muted">None: every call runs the same query.</p>
          )}
          {parameters.map((parameter, index) => (
            <div key={index} className="flex flex-wrap items-end gap-3">
              <Field label="Name">
                <Input
                  required
                  pattern="[a-z_][a-z0-9_]*"
                  maxLength={63}
                  value={parameter.name}
                  onChange={(event) => change(index, { name: event.target.value })}
                />
              </Field>
              <Field label="Type">
                <Select
                  value={parameter.type}
                  onValueChange={(type) => change(index, { type })}
                  options={PARAMETER_TYPES}
                />
              </Field>
              <Field label="Default">
                <Input
                  value={parameter.default}
                  placeholder="none: the caller must give it"
                  onChange={(event) => change(index, { default: event.target.value })}
                />
              </Field>
              <Field label="Description">
                <Input
                  maxLength={500}
                  value={parameter.description}
                  onChange={(event) => change(index, { description: event.target.value })}
                />
              </Field>
              <Button
                type="button"
                variant="quiet"
                onClick={() => setParameters(parameters.filter((_, i) => i !== index))}
              >
                Remove
              </Button>
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="button"
              variant="quiet"
              disabled={parameters.length >= 20}
              onClick={() =>
                setParameters([
                  ...parameters,
                  { name: '', type: 'string', default: '', description: '' },
                ])
              }
            >
              Add a parameter
            </Button>
            {missing.length > 0 && (
              <Button
                type="button"
                variant="quiet"
                onClick={() =>
                  setParameters([
                    ...parameters,
                    ...missing.map((name) => ({
                      name,
                      type: 'string' as const,
                      default: '',
                      description: '',
                    })),
                  ])
                }
              >
                Add {missing.map((name) => `:${name}`).join(', ')} from the query
              </Button>
            )}
          </div>
        </Fieldset>
        <RunAsField
          project={project}
          value={runAs}
          onChange={setRunAs}
          hint="The service account every call runs as, whoever makes it."
        />
        <Field
          label="Most rows per call"
          hint={
            <>
              At most {MAX_ROWS.toLocaleString()}. A caller may ask for fewer, never more.
            </>
          }
        >
          <Input
            type="number"
            required
            min={1}
            max={MAX_ROWS}
            value={maxRows}
            onChange={(event) => setMaxRows(Number(event.target.value))}
          />
        </Field>
      </FormSection>
    </>
  )
}
