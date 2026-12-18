import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogQuery } from '@/features/catalogs/api'
import { ApiError } from '@/api/client'
import { useCanManageProject } from '@/features/projects/api'
import {
  useDeleteVolume,
  useRefreshFolders,
  useRenameVolume,
  volumeQuery,
  type VolumeRef,
} from '@/features/catalogs/api'
import { DeleteForm } from '@/components/DeleteForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Breadcrumbs, FolderTable } from '@/features/catalogs/VolumeFiles'
import { copyPath } from '@/features/catalogs/copyPath'
import { VolumeUploads } from '@/features/catalogs/VolumeUploads'

type VolumeSearch = { path?: string }

export const Route = createFileRoute('/p/$project/catalogs/$catalog/volumes/$namespace/$volume')({
  // The folder shown, relative to the volume and ending with "/"; none for the volume itself.
  validateSearch: (search: Record<string, unknown>): VolumeSearch => {
    const path = typeof search.path === 'string' ? search.path.replace(/^\/+/, '') : ''
    return path ? { path: path.endsWith('/') ? path : `${path}/` } : {}
  },
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(volumeQuery(toRef(params)))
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

function toRef(params: {
  project: string
  catalog: string
  namespace: string
  volume: string
}): VolumeRef {
  return {
    project: params.project,
    catalog: params.catalog,
    namespace: params.namespace,
    volume: params.volume,
  }
}

function VolumePage() {
  const params = Route.useParams()
  const ref = toRef(params)
  const folder = Route.useSearch().path ?? ''
  const navigate = useNavigate()
  const { data: volume } = useSuspenseQuery(volumeQuery(ref))
  const { data: catalog } = useSuspenseQuery(catalogQuery(ref.project, ref.catalog))
  const canManage = useCanManageProject(ref.project)
  const remove = useDeleteVolume(ref)
  const refresh = useRefreshFolders(ref)

  return (
    <>
      <PageHeader
        back={
          <Link
            to="/p/$project/catalogs/$catalog"
            params={{ project: ref.project, catalog: ref.catalog }}
          >
            {catalog.display_name}
          </Link>
        }
        title={
          <span className="inline-flex items-center gap-2">
            <Icon name="volume" size={24} className="text-muted" />
            {volume.namespace}.{volume.name}
          </span>
        }
      />
      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <code className="break-all">{volume.path + folder}</code>
          <Button type="button" variant="quiet" onClick={() => copyPath(volume.path + folder)}>
            <Icon name="copy" />
            Copy path
          </Button>
        </div>
        {/* Keyed by the volume: another volume starts with no uploads of this one. */}
        <VolumeUploads key={volume.id} volume={ref} folder={folder} onUploaded={refresh} />
        <Breadcrumbs volume={ref} root={volume.path} folder={folder} />
        <FolderTable volume={ref} root={volume.path} folder={folder} />
      </Card>
      {canManage && (
        <>
          <RenameVolumeForm volumeRef={ref} name={volume.name} />
          <DeleteForm
            noun="volume"
            slug={volume.name}
            remove={remove}
            onDeleted={() =>
              navigate({
                to: '/p/$project/catalogs/$catalog',
                params: { project: ref.project, catalog: ref.catalog },
              })
            }
          >
            <p>
              This deletes the volume and every file in it, and stops its uploads. It cannot be
              undone.
            </p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

// As NAME_PATTERN in control_plane/volumes/models.py.
const NAME_PATTERN = '[a-z_][a-z0-9_]{0,62}'

function RenameVolumeForm({ volumeRef, name }: { volumeRef: VolumeRef; name: string }) {
  const navigate = useNavigate()
  const rename = useRenameVolume(volumeRef)
  const [newName, setNewName] = useState(name)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    rename.mutate(newName, {
      onSuccess: (volume) =>
        navigate({
          to: '/p/$project/catalogs/$catalog/volumes/$namespace/$volume',
          params: { ...volumeRef, volume: volume.name },
          replace: true,
        }),
    })
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Rename</h2>
      <label>
        Name
        <input
          required
          pattern={NAME_PATTERN}
          value={newName}
          onChange={(event) => setNewName(event.target.value)}
        />
        <small className="text-muted">
          Changes the paths of its files, which stay where they are. Whatever reads them by
          their old path must use the new one.
        </small>
      </label>
      <ErrorMessage error={rename.error} />
      <Button type="submit" disabled={rename.isPending || newName === name}>
        {rename.isPending ? 'Renaming…' : 'Rename volume'}
      </Button>
    </Card>
  )
}

function VolumeNotFound() {
  const { project, catalog, namespace, volume } = Route.useParams()

  return (
    <Card>
      <h2>Volume not found</h2>
      <p>
        There is no volume <code>{`${catalog}.${namespace}.${volume}`}</code> in this project.
      </p>
      <Link to="/p/$project/catalogs/$catalog" params={{ project, catalog }}>
        Back to the catalog
      </Link>
    </Card>
  )
}
