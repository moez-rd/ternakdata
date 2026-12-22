import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Button } from '@/components/ui/Button'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
import { catalogQuery, useUpdateCatalog } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import { toast } from '@/lib/toast'

export const Route = createFileRoute('/p/$project/catalog/$catalog/_tabs/settings')({
  component: CatalogSettings,
})

function CatalogSettings() {
  const { project, catalog: name } = Route.useParams()
  const { data: catalog } = useSuspenseQuery(catalogQuery(project, name))
  const canManage = useCanManageProject(project)
  const update = useUpdateCatalog(project, name)
  const [displayName, setDisplayName] = useState(catalog.display_name)
  const [description, setDescription] = useState(catalog.description)
  const changed = displayName !== catalog.display_name || description !== catalog.description

  if (!canManage) {
    return <p className="m-0 text-muted">Only the project owners change a catalog.</p>
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      { display_name: displayName, description },
      { onSuccess: () => toast.add({ title: 'Catalog saved.' }) },
    )
  }

  return (
    <form onSubmit={onSubmit} className="max-w-[40rem]">
      <Field>
        <FieldLabel>Display name</FieldLabel>
        <FieldInput
          required
          maxLength={100}
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
        />
        <FieldDescription>
          Its name in SQL, <code>{name}</code>, never changes.
        </FieldDescription>
      </Field>
      <Field className="max-w-none">
        <FieldLabel>Description</FieldLabel>
        <FieldInput
          render={<textarea rows={4} maxLength={2000} />}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </Field>
      <ErrorMessage error={update.error} />
      <Button type="submit" disabled={!changed || update.isPending}>
        {update.isPending ? 'Saving…' : 'Save'}
      </Button>
    </form>
  )
}
