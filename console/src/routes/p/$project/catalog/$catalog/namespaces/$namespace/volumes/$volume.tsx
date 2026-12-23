import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError } from '@/api/client'
import { Icon } from '@/components/Icon'
import { DetailPage } from '@/components/templates/DetailPage'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { MenuItem } from '@/components/ui/Menu'
import { useDeleteVolume, useRefreshFolders, volumeQuery, type VolumeRef } from '@/features/catalogs/api'
import { copyPath } from '@/features/catalogs/copyPath'
import { RenameVolumeDialog } from '@/features/catalogs/dialogs'
import { breadcrumb, namespaceLink } from '@/features/catalogs/paths'
import { Breadcrumbs, FolderTable } from '@/features/catalogs/VolumeFiles'
import { VolumeUploads } from '@/features/catalogs/VolumeUploads'
import { useCanManageProject } from '@/features/projects/api'

type VolumeSearch = { path?: string }

export const Route = createFileRoute('/p/$project/catalog/$catalog/namespaces/$namespace/volumes/$volume')({
  // The folder shown, relative to the volume and ending with "/"; none for the volume itself.
  validateSearch: (search: Record<string, unknown>): VolumeSearch => {
    const path = typeof search.path === 'string' ? search.path.replace(/^\/+/, '') : ''
    return path ? { path: path.endsWith('/') ? path : `${path}/` } : {}
  },
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(volumeQuery(params))
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: VolumeNotFound,
  component: VolumePage,
})

function VolumePage() {
  const { project, catalog, namespace, volume: name } = Route.useParams()
  const ref: VolumeRef = { project, catalog, namespace, volume: name }
  const folder = Route.useSearch().path ?? ''
  const navigate = useNavigate()
  const { data: volume } = useSuspenseQuery(volumeQuery(ref))
  const canManage = useCanManageProject(project)
  const remove = useDeleteVolume(ref)
  const refresh = useRefreshFolders(ref)
  const [renaming, setRenaming] = useState(false)

  return (
    <DetailPage
      kind="Volume"
      breadcrumb={breadcrumb(project, [catalog, namespace, name])}
      title={name}
      summary={volume.path}
      action={
        <Button type="button" variant="quiet" onClick={() => copyPath(volume.path + folder)}>
          <Icon name="copy" />
          Copy path
        </Button>
      }
      menu={
        (canManage || volume.may_manage) && (
          <>
            {canManage && (
              <MenuItem
                onClick={() =>
                  void navigate({
                    to: '/p/$project/ingestions/new',
                    params: { project },
                    search: { volume: `${catalog}.${namespace}.${name}`, path: folder },
                  })
                }
              >
                <Icon name="ingestions" />
                Load into table
              </MenuItem>
            )}
            {volume.may_manage && (
              <MenuItem onClick={() => setRenaming(true)}>
                <Icon name="rename" />
                Rename volume
              </MenuItem>
            )}
          </>
        )
      }
      remove={
        volume.may_manage
          ? {
              noun: 'volume',
              name,
              remove,
              onDeleted: () => void navigate(namespaceLink(project, catalog, [namespace])),
              children: (
                <p>This deletes the volume and every file in it, and stops its uploads. It cannot be undone.</p>
              ),
            }
          : undefined
      }
    >
      {/* Keyed by the volume: another volume starts with no uploads of this one. */}
      {volume.may_write && (
        <VolumeUploads key={volume.id} volume={ref} folder={folder} onUploaded={refresh} />
      )}
      <Breadcrumbs volume={ref} root={volume.path} folder={folder} />
      <FolderTable volume={ref} root={volume.path} folder={folder} mayWrite={volume.may_write} />
      {/* Keyed by the name: the form starts from the current one. */}
      <RenameVolumeDialog key={name} volume={ref} open={renaming} onOpenChange={setRenaming} />
    </DetailPage>
  )
}

function VolumeNotFound() {
  const { catalog, namespace, volume } = Route.useParams()
  return (
    <EmptyState title="Volume not found" className="m-8">
      There is no volume <code>{[catalog, namespace, volume].join('.')}</code>.
    </EmptyState>
  )
}
