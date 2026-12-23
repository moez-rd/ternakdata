import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState } from 'react'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { catalogsQuery } from '@/features/catalogs/api'
import { CreateCatalogDialog } from '@/features/catalogs/dialogs'
import { useCanManageProject } from '@/features/projects/api'

export const Route = createFileRoute('/p/$project/catalog/')({
  component: NothingSelected,
})

function NothingSelected() {
  const { project } = Route.useParams()
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const canManage = useCanManageProject(project)
  const [creating, setCreating] = useState(false)

  if (catalogs.length > 0) {
    return (
      <>
        <h1 className="sr-only">Catalog</h1>
        <EmptyState title="Nothing selected" className="m-8">
          Pick a catalog, namespace, table or volume in the tree.
        </EmptyState>
      </>
    )
  }
  return (
    <>
      <h1 className="sr-only">Catalog</h1>
      <EmptyState
        title={canManage ? 'No catalogs' : 'No catalogs you may read'}
        className="m-8"
        action={
          canManage && (
            <>
              <Button type="button" onClick={() => setCreating(true)}>
                <Icon name="plus" />
                Create catalog
              </Button>
              <CreateCatalogDialog project={project} open={creating} onOpenChange={setCreating} />
            </>
          )
        }
      >
        A catalog holds namespaces, tables and volumes.
        {!canManage && ' Ask a project owner to give you access to one, or to something in it.'}
      </EmptyState>
    </>
  )
}
