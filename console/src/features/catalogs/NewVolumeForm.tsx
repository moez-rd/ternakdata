import { useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { useCreateVolume } from '@/features/catalogs/api'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'

// As NAME_PATTERN and NAMESPACE_PATTERN in control_plane/volumes/models.py.
const NAME_PATTERN = '[a-z_][a-z0-9_]{0,62}'
const NAMESPACE_PATTERN = '[A-Za-z_][A-Za-z0-9_]{0,62}'

/** Creates a volume in a namespace of the catalog, which is created too if missing. */
export function NewVolumeForm({ projectSlug, catalog }: { projectSlug: string; catalog: string }) {
  const navigate = useNavigate()
  const create = useCreateVolume(projectSlug, catalog)
  const [namespace, setNamespace] = useState('')
  const [name, setName] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    create.mutate(
      { namespace, name },
      {
        onSuccess: (volume) =>
          navigate({
            to: '/p/$project/catalogs/$catalog/volumes/$namespace/$volume',
            params: {
              project: projectSlug,
              catalog,
              namespace: volume.namespace,
              volume: volume.name,
            },
          }),
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>New volume</h2>
      <p className="text-muted">
        A folder of files beside the tables of a namespace, such as CSV exports or PDFs.
      </p>
      <div className="flex flex-wrap gap-4">
        <label>
          Namespace
          <input
            required
            pattern={NAMESPACE_PATTERN}
            value={namespace}
            onChange={(event) => setNamespace(event.target.value)}
          />
          <small className="text-muted">Created if it does not exist.</small>
        </label>
        <label>
          Name
          <input
            required
            pattern={NAME_PATTERN}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <small className="text-muted">Lowercase letters, digits and underscores.</small>
        </label>
      </div>
      <p className="text-muted">
        Its files:{' '}
        <code>
          volume://{catalog}/{namespace || 'namespace'}/{name || 'name'}/…
        </code>
      </p>
      <ErrorMessage error={create.error} />
      <Button type="submit" disabled={create.isPending}>
        <Icon name="plus" />
        {create.isPending ? 'Creating…' : 'Create volume'}
      </Button>
    </Card>
  )
}
