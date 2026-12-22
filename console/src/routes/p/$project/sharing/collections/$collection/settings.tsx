import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { ProtocolKind, Collection } from '@/api/client'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Details } from '@/components/ui/Details'
import { useCanManageProject } from '@/features/projects/api'
import { collectionQuery, useRenameCollection, useUpdateCollection } from '@/features/sharing/api'
import { ProtocolsField } from '@/features/sharing/ProtocolsField'
import { formatDateTime } from '@/lib/format'
import { Field } from '@/components/ui/Field'
import { Textarea } from '@/components/ui/Input'

export const Route = createFileRoute('/p/$project/sharing/collections/$collection/settings')({
  component: CollectionSettings,
})

function CollectionSettings() {
  const { project, collection: id } = Route.useParams()
  const { data: collection } = useSuspenseQuery(collectionQuery(project, id))
  const canManage = useCanManageProject(project)
  const rename = useRenameCollection(project, id)

  if (!canManage) {
    return <p className="m-0 text-muted">Only the project owners change a collection.</p>
  }

  return (
    <div className="flex max-w-[40rem] flex-col gap-4">
      <Details>
        <dt>Created</dt>
        <dd>{formatDateTime(collection.created_at)}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(collection.updated_at)}</dd>
      </Details>
      <SettingsForm project={project} collection={collection} />
      <DisplayNameForm displayName={collection.display_name} rename={rename} />
    </div>
  )
}

function SettingsForm({ project, collection }: { project: string; collection: Collection }) {
  const update = useUpdateCollection(project, collection.id)
  const [description, setDescription] = useState(collection.description)
  const [protocols, setProtocols] = useState<ProtocolKind[]>(collection.protocols)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      { description, protocols },
      {
        onSuccess: (saved) => {
          setDescription(saved.description)
          setProtocols(saved.protocols)
        },
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Settings</h2>
      <Field label="Description" optional>
        <Textarea
          rows={2}
          maxLength={2000}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </Field>
      <ProtocolsField value={protocols} onChange={setProtocols} />
      {update.isSuccess && !update.isPending && (
        <Banner tone="ok" role="status" className="mb-2" onDismiss={() => update.reset()}>
          Settings saved.
        </Banner>
      )}
      <ErrorMessage error={update.error} />
      <div>
        <Button type="submit" disabled={update.isPending}>
          {update.isPending ? 'Saving…' : 'Save settings'}
        </Button>
      </div>
    </Card>
  )
}
