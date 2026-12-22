import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Button } from '@/components/ui/Button'
import { catalogQuery, useUpdateCatalog } from '@/features/catalogs/api'
import { useCanManageProject } from '@/features/projects/api'
import { toast } from '@/lib/toast'
import { Field } from '@/components/ui/Field'
import { Input, Textarea } from '@/components/ui/Input'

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
    <form onSubmit={onSubmit} className="flex max-w-[40rem] flex-col gap-4 [&>button]:self-start">
      <Field
        label="Display name"
        hint={
          <>
            Its name in SQL, <code>{name}</code>, never changes.
          </>
        }
      >
        <Input
          required
          maxLength={100}
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
        />
      </Field>
      <Field label="Description" optional>
        <Textarea
          rows={4}
          maxLength={2000}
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
