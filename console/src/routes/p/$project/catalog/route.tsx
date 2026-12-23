import { createFileRoute, Outlet, useParams } from '@tanstack/react-router'
import { useState } from 'react'
import { Icon } from '@/components/Icon'
import { Explorer } from '@/components/templates/Explorer'
import { Button } from '@/components/ui/Button'
import { Tooltip } from '@/components/ui/Tooltip'
import { catalogsQuery } from '@/features/catalogs/api'
import { CatalogTree, type Selection } from '@/features/catalogs/CatalogTree'
import { CreateCatalogDialog } from '@/features/catalogs/dialogs'
import { fromNamespaceParam } from '@/features/catalogs/paths'
import { useCanManageProject } from '@/features/projects/api'

// The catalog explorer: the project's catalogs in a tree, the selected object on the right.
// Where each object lives in the URL is in features/catalogs/paths.ts.
export const Route = createFileRoute('/p/$project/catalog')({
  staticData: { template: true },
  loader: ({ context, params }) => context.queryClient.ensureQueryData(catalogsQuery(params.project)),
  component: CatalogExplorer,
})

function CatalogExplorer() {
  const { project } = Route.useParams()
  const params = useParams({ strict: false })
  const canManage = useCanManageProject(project)
  const [creating, setCreating] = useState(false)
  const selection: Selection | undefined = params.catalog
    ? {
        catalog: params.catalog,
        namespace: params.namespace ? fromNamespaceParam(params.namespace) : undefined,
        table: params.table,
        volume: params.volume,
      }
    : undefined

  return (
    <Explorer
      name="catalog"
      label="Catalog tree"
      title="Catalog"
      views={[
        {
          label: 'Catalog',
          actions: canManage && (
            <>
              <Tooltip label="Create catalog">
                <Button
                  type="button"
                  variant="quiet"
                  size="sm"
                  iconOnly
                  aria-label="Create catalog"
                  className="size-7 border-transparent text-muted hover:text-text"
                  onClick={() => setCreating(true)}
                >
                  <Icon name="plus" />
                </Button>
              </Tooltip>
              <CreateCatalogDialog project={project} open={creating} onOpenChange={setCreating} />
            </>
          ),
          panel: <CatalogTree project={project} selection={selection} />,
        },
      ]}
    >
      <Outlet />
    </Explorer>
  )
}
