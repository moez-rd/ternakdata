import { useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useState, type ComponentProps, type FormEvent, type ReactNode } from 'react'
import { DeleteDialog } from '@/components/DeleteForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogActions, DialogClose, DialogContent } from '@/components/ui/Dialog'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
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

export type FinalFocus = ComponentProps<typeof DialogContent>['finalFocus']

interface DialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Where focus goes once it closes, such as the tree row whose menu opened it. */
  finalFocus?: FinalFocus
}

// As SLUG_PATTERN in control_plane/catalogs/models.py: the slug is the catalog name in SQL.
const SLUG_PATTERN = '[a-z][a-z0-9_]{1,39}'
// A plain SQL identifier, as Identifier in ternakdata_connectors/types.py.
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]{0,62}'
// As NAME_PATTERN in control_plane/volumes/models.py.
const VOLUME_PATTERN = '[a-z_][a-z0-9_]{0,62}'

/** Suggests a slug from the display name: "Sales Sandbox" becomes "sales_sandbox". */
function slugify(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^[^a-z]+/, '')
    .slice(0, 40)
    .replace(/_+$/, '')
}

/** A dialog's form: its fields, the error of the last try, then Cancel and the submit button. */
function DialogForm({
  submit,
  pending,
  isPending,
  error,
  disabled,
  onSubmit,
  children,
}: {
  submit: string
  /** The button's label while it runs: "Creating…". */
  pending: string
  isPending: boolean
  error: Error | null
  disabled?: boolean
  onSubmit: () => void
  children: ReactNode
}) {
  function handle(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onSubmit()
  }
  return (
    <form className="flex flex-col gap-4 [&>*]:m-0 [&>*]:max-w-none" onSubmit={handle}>
      {children}
      <ErrorMessage error={error} />
      <DialogActions>
        <DialogClose render={<Button type="button" variant="quiet" />}>Cancel</DialogClose>
        <Button type="submit" disabled={disabled || isPending}>
          {isPending ? pending : submit}
        </Button>
      </DialogActions>
    </form>
  )
}

export function CreateCatalogDialog({ project, open, onOpenChange, finalFocus }: DialogProps & { project: string }) {
  const navigate = useNavigate()
  const { data: details } = useQuery(projectQuery(project))
  const create = useCreateCatalog(project)
  const [displayName, setDisplayName] = useState('')
  // null until the slug is edited; until then it follows the display name.
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [description, setDescription] = useState('')
  const slug = editedSlug ?? slugify(displayName)
  const ready = details?.status === 'active'

  function onChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setDisplayName('')
      setEditedSlug(null)
      setDescription('')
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
              { slug, display_name: displayName, description },
              {
                onSuccess: (catalog) => {
                  onChange(false)
                  void navigate(catalogLink(project, catalog.slug))
                },
              },
            )
          }
        >
          <Field>
            <FieldLabel>Display name</FieldLabel>
            <FieldInput
              required
              maxLength={100}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </Field>
          <Field>
            <FieldLabel>Name in SQL</FieldLabel>
            <FieldInput
              required
              pattern={SLUG_PATTERN}
              value={slug}
              onChange={(event) => setEditedSlug(event.target.value)}
            />
            <FieldDescription>
              Tables are named <code>{slug || 'catalog'}.namespace.table</code>. 2 to 40 lowercase
              letters, digits or underscores, starting with a letter. It cannot be changed later.
            </FieldDescription>
          </Field>
          <Field>
            <FieldLabel className="flex-row gap-1">
              Description <span className="font-normal text-muted">(optional)</span>
            </FieldLabel>
            <FieldInput
              render={<textarea rows={3} maxLength={2000} />}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          </Field>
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
          <Field>
            <FieldLabel>Name</FieldLabel>
            <FieldInput
              required
              pattern={IDENTIFIER_PATTERN}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
            <FieldDescription>
              Tables in it are named <code>{catalog}.{name || 'namespace'}.table</code>. Letters,
              digits and underscores, not starting with a digit.
            </FieldDescription>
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
          <Field>
            <FieldLabel>Name</FieldLabel>
            <FieldInput
              required
              pattern={VOLUME_PATTERN}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
            <FieldDescription>
              Its files are at{' '}
              <code>
                volume://{catalog}/{namespace}/{name || 'name'}/…
              </code>
              . Lowercase letters, digits and underscores.
            </FieldDescription>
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
          <Field>
            <FieldLabel>Name</FieldLabel>
            <FieldInput
              required
              pattern={VOLUME_PATTERN}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
            <FieldDescription>
              Its files keep their place, but their paths change: whatever reads them by the old
              path must use the new one.
            </FieldDescription>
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
    <DeleteDialog noun="catalog" slug={catalog} remove={remove} onDeleted={onDeleted} {...props}>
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
      slug={namespace.join('.')}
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
    <DeleteDialog noun="volume" slug={volume.volume} remove={remove} onDeleted={onDeleted} {...props}>
      <p>This deletes the volume and every file in it, and stops its uploads. It cannot be undone.</p>
    </DeleteDialog>
  )
}
