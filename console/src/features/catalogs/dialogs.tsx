import { useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useState, type ComponentProps } from 'react'
import { DeleteDialog } from '@/components/DeleteForm'
import { DialogForm } from '@/components/DialogForm'
import { Banner } from '@/components/ui/Banner'
import { Checkbox } from '@/components/ui/Checkbox'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import {
  useCreateCatalog,
  useCreateNamespace,
  useCreateVolume,
  useDeleteCatalog,
  useDeleteNamespace,
  useDeleteVolume,
  useRenameVolume,
  type VolumeRef,
} from '@/features/catalogs/api'
import { catalogLink, namespaceLink, volumeLink } from '@/features/catalogs/paths'
import { projectQuery } from '@/features/projects/api'
import { Field } from '@/components/ui/Field'
import { Input, Textarea } from '@/components/ui/Input'

export type FinalFocus = ComponentProps<typeof DialogContent>['finalFocus']

interface DialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Where focus goes once it closes, such as the tree row whose menu opened it. */
  finalFocus?: FinalFocus
}

// As SQL_NAME_PATTERN in control_plane/catalogs/models.py.
const SQL_NAME_PATTERN = '[a-z][a-z0-9_]{1,39}'
// A plain SQL identifier, as Identifier in ternakdata_connectors/types.py.
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]{0,62}'
// As NAME_PATTERN in control_plane/volumes/models.py.
const VOLUME_PATTERN = '[a-z_][a-z0-9_]{0,62}'

/** Suggests a name in SQL from the display name: "Sales Sandbox" becomes "sales_sandbox". */
function sqlNameOf(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^[^a-z]+/, '')
    .slice(0, 40)
    .replace(/_+$/, '')
}

export function CreateCatalogDialog({ project, open, onOpenChange, finalFocus }: DialogProps & { project: string }) {
  const navigate = useNavigate()
  const { data: details } = useQuery(projectQuery(project))
  const create = useCreateCatalog(project)
  const [displayName, setDisplayName] = useState('')
  // null until the name in SQL is edited; until then it follows the display name.
  const [editedSqlName, setEditedSqlName] = useState<string | null>(null)
  const [description, setDescription] = useState('')
  const [allPeopleRead, setAllPeopleRead] = useState(true)
  const sqlName = editedSqlName ?? sqlNameOf(displayName)
  const ready = details?.status === 'active'

  function onChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setDisplayName('')
      setEditedSqlName(null)
      setDescription('')
      setAllPeopleRead(true)
      create.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={onChange}>
      <DialogContent
        title="Create catalog"
        description="A catalog holds namespaces, tables and volumes."
        finalFocus={finalFocus}
      >
        {details && !ready && (
          <Banner tone="info">Catalogs can be created once the project is active.</Banner>
        )}
        <DialogForm
          submit="Create catalog"
          pending="Creating…"
          error={create.error}
          isPending={create.isPending}
          disabled={!ready}
          onSubmit={() =>
            create.mutate(
              {
                display_name: displayName,
                sql_name: sqlName,
                description,
                all_people_read: allPeopleRead,
              },
              {
                onSuccess: (catalog) => {
                  onChange(false)
                  void navigate(catalogLink(project, catalog.sql_name))
                },
              },
            )
          }
        >
          <Field label="Display name">
            <Input
              required
              maxLength={100}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </Field>
          <Field
            label="Name in SQL"
            hint={
              <>
                Tables are named <code>{sqlName || 'catalog'}.namespace.table</code>. 2 to 40 lowercase
                letters, digits or underscores, starting with a letter. It cannot be changed later.
              </>
            }
          >
            <Input
              required
              pattern={SQL_NAME_PATTERN}
              value={sqlName}
              onChange={(event) => setEditedSqlName(event.target.value)}
            />
          </Field>
          <Field label="Description" optional>
            <Textarea
              rows={3} maxLength={2000} 
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          </Field>
          <div className="flex flex-col gap-1">
            <Checkbox checked={allPeopleRead} onCheckedChange={setAllPeopleRead}>
              All people may read it
            </Checkbox>
            <p className="m-0 text-sm text-muted">
              All people are the members of the project, without its service accounts. Change it
              later on the page Access.
            </p>
          </div>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

export function CreateNamespaceDialog({
  project,
  catalog,
  open,
  onOpenChange,
  finalFocus,
}: DialogProps & { project: string; catalog: string }) {
  const navigate = useNavigate()
  const create = useCreateNamespace(project, catalog)
  const [name, setName] = useState('')

  function onChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setName('')
      create.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={onChange}>
      <DialogContent
        title="Create namespace"
        description={`A namespace of ${catalog} groups tables and volumes.`}
        finalFocus={finalFocus}
      >
        <DialogForm
          submit="Create namespace"
          pending="Creating…"
          error={create.error}
          isPending={create.isPending}
          onSubmit={() =>
            create.mutate([name], {
              onSuccess: (namespace) => {
                onChange(false)
                void navigate(namespaceLink(project, catalog, namespace))
              },
            })
          }
        >
          <Field
            label="Name"
            hint={
              <>
                Tables in it are named <code>{catalog}.{name || 'namespace'}.table</code>. Letters,
                digits and underscores, not starting with a digit.
              </>
            }
          >
            <Input
              required
              pattern={IDENTIFIER_PATTERN}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </Field>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

export function CreateVolumeDialog({
  project,
  catalog,
  namespace,
  open,
  onOpenChange,
  finalFocus,
}: DialogProps & { project: string; catalog: string; namespace: string }) {
  const navigate = useNavigate()
  const create = useCreateVolume(project, catalog)
  const [name, setName] = useState('')

  function onChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setName('')
      create.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={onChange}>
      <DialogContent
        title="Create volume"
        description="A folder of files beside the tables, such as CSV exports or PDFs."
        finalFocus={finalFocus}
      >
        <DialogForm
          submit="Create volume"
          pending="Creating…"
          error={create.error}
          isPending={create.isPending}
          onSubmit={() =>
            create.mutate(
              { namespace, name },
              {
                onSuccess: (volume) => {
                  onChange(false)
                  void navigate(volumeLink(project, catalog, volume.namespace, volume.name))
                },
              },
            )
          }
        >
          <Field
            label="Name"
            hint={
              <>
                Its files are at{' '}
                <code>
                volume://{catalog}/{namespace}/{name || 'name'}/…
                </code>
                . Lowercase letters, digits and underscores.
              </>
            }
          >
            <Input
              required
              pattern={VOLUME_PATTERN}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </Field>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

export function RenameVolumeDialog({
  volume,
  open,
  onOpenChange,
  finalFocus,
}: DialogProps & { volume: VolumeRef }) {
  const navigate = useNavigate()
  const rename = useRenameVolume(volume)
  const [name, setName] = useState(volume.volume)

  function onChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setName(volume.volume)
      rename.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={onChange}>
      <DialogContent title="Rename volume" finalFocus={finalFocus}>
        <DialogForm
          submit="Rename volume"
          pending="Renaming…"
          error={rename.error}
          isPending={rename.isPending}
          disabled={name === volume.volume}
          onSubmit={() =>
            rename.mutate(name, {
              onSuccess: (renamed) => {
                onChange(false)
                void navigate({
                  ...volumeLink(volume.project, volume.catalog, volume.namespace, renamed.name),
                  replace: true,
                })
              },
            })
          }
        >
          <Field
            label="Name"
            hint="Its files keep their place, but their paths change: whatever reads them by the old path must use the new one."
          >
            <Input
              required
              pattern={VOLUME_PATTERN}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </Field>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

export function DeleteCatalogDialog({
  project,
  catalog,
  onDeleted,
  ...props
}: DialogProps & { project: string; catalog: string; onDeleted: () => void }) {
  const remove = useDeleteCatalog(project, catalog)
  return (
    <DeleteDialog noun="catalog" name={catalog} remove={remove} onDeleted={onDeleted} {...props}>
      <p>
        This deletes the catalog on the catalog server (Lakekeeper) and its bucket, with every
        file in it, its volumes' too. It cannot be undone. The catalog server refuses while the
        catalog still holds namespaces or tables.
      </p>
    </DeleteDialog>
  )
}

export function DeleteNamespaceDialog({
  project,
  catalog,
  namespace,
  onDeleted,
  ...props
}: DialogProps & { project: string; catalog: string; namespace: string[]; onDeleted: () => void }) {
  const remove = useDeleteNamespace(project, catalog, namespace)
  return (
    <DeleteDialog
      noun="namespace"
      name={namespace.join('.')}
      remove={remove}
      onDeleted={onDeleted}
      {...props}
    >
      <p>Only an empty namespace can be deleted: drop its tables and delete its volumes first.</p>
    </DeleteDialog>
  )
}

export function DeleteVolumeDialog({
  volume,
  onDeleted,
  ...props
}: DialogProps & { volume: VolumeRef; onDeleted: () => void }) {
  const remove = useDeleteVolume(volume)
  return (
    <DeleteDialog noun="volume" name={volume.volume} remove={remove} onDeleted={onDeleted} {...props}>
      <p>This deletes the volume and every file in it, and stops its uploads. It cannot be undone.</p>
    </DeleteDialog>
  )
}
