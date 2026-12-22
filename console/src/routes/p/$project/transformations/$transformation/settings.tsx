import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { Transformation } from '@/api/client'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Checkbox } from '@/components/ui/Checkbox'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { catalogsQuery } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import {
  transformationQuery,
  useCodeSource,
  useRenameTransformation,
  useTransformationKind,
  useUpdateTransformation,
} from '@/features/transformations/api'
import { settingsToSave } from '@/features/transformations/kinds'
import { CodeFields, KindFields } from '@/features/transformations/TransformationFields'
import type { Values } from '@/lib/jsonSchema'

export const Route = createFileRoute('/p/$project/transformations/$transformation/settings')({
  component: TransformationSettings,
})

function TransformationSettings() {
  const { project, transformation: id } = Route.useParams()
  const { data: transformation } = useSuspenseQuery(transformationQuery(project, id))
  const canManage = useCanManageProject(project)
  const rename = useRenameTransformation(project, id)

  if (!canManage) {
    return <p className="m-0 text-muted">Only the project owners change a transformation.</p>
  }

  return (
    <div className="flex max-w-[40rem] flex-col gap-4">
      <SettingsForm project={project} transformation={transformation} />
      <DisplayNameForm displayName={transformation.display_name} rename={rename} />
    </div>
  )
}

/** A SQL identifier, as the API accepts for namespaces. */
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]*'

function SettingsForm({
  project,
  transformation,
}: {
  project: string
  transformation: Transformation
}) {
  const update = useUpdateTransformation(project, transformation.id)
  const kind = useTransformationKind(transformation.kind)
  const source = useCodeSource(transformation.code.kind)
  const { data: catalogs } = useQuery(catalogsQuery(project))
  const activeCatalogs = (catalogs ?? []).filter((catalog) => catalog.status === 'active')
  const [code, setCode] = useState<Values>(transformation.code)
  const [settings, setSettings] = useState<Values>(transformation.settings)
  const [secret, setSecret] = useState('')
  const [removeSecret, setRemoveSecret] = useState(false)
  const [catalog, setCatalog] = useState(transformation.catalog)
  const [namespace, setNamespace] = useState(transformation.namespace)
  // As the control plane decides for Git: a token is kept for the same repository only.
  const saved = transformation.code
  const newPlace = saved.kind === 'git' && code.url !== saved.url
  const secretLabel = source.secret?.label.toLowerCase() ?? 'secret'

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      {
        code: code as Transformation['code'],
        settings: settingsToSave(kind.kind, settings, code, catalog),
        // Empty removes the saved secret; null keeps it.
        code_secret: removeSecret ? '' : secret || null,
        catalog,
        namespace,
      },
      {
        onSuccess: (updated) => {
          setCode(updated.code)
          setSettings(updated.settings)
          setSecret('')
          setRemoveSecret(false)
          setCatalog(updated.catalog)
          setNamespace(updated.namespace)
        },
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Settings</h2>
      <CodeFields
        project={project}
        kind={kind.kind}
        source={source}
        code={code}
        onChange={setCode}
        secret={secret}
        onSecretChange={setSecret}
        savedSecret={transformation.has_code_secret && !newPlace && !removeSecret}
      />
      {transformation.has_code_secret &&
        (newPlace ? (
          <Banner tone="warn">
            The saved {secretLabel} is removed with a new repository URL: enter one for the new
            repository if it needs it.
          </Banner>
        ) : (
          <Checkbox checked={removeSecret} onCheckedChange={setRemoveSecret}>
            Remove the saved {secretLabel}
          </Checkbox>
        ))}
      <KindFields
        project={project}
        kind={kind}
        settings={settings}
        onChange={setSettings}
        catalog={catalog}
        workspace={source.kind === 'workspace'}
      />
      <Field label="Into catalog">
        <Select
          value={catalog}
          onValueChange={setCatalog}
          options={activeCatalogs.map((c) => ({
            value: c.sql_name,
              label: c.sql_name,
          }))}
        />
      </Field>
      <Field label="Default namespace">
        <Input
          required
          pattern={IDENTIFIER_PATTERN}
          maxLength={63}
          value={namespace}
          onChange={(event) => setNamespace(event.target.value)}
        />
      </Field>
      {update.isSuccess && !update.isPending && (
        <Banner tone="ok" role="status" className="mb-2" onDismiss={() => update.reset()}>
          Settings saved.
        </Banner>
      )}
      <ErrorMessage error={update.error} />
      <Button type="submit" disabled={update.isPending}>
        {update.isPending ? 'Saving…' : 'Save settings'}
      </Button>
    </Card>
  )
}
