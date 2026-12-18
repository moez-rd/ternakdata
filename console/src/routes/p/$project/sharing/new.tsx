import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { ProtocolKind } from '@/api/client'
import { useCanManageProject } from '@/features/projects/api'
import { protocolsQuery, useCreateShare } from '@/features/sharing/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { ErrorMessage } from '@/components/ErrorMessage'
import { PageHeader } from '@/components/PageHeader'
import { ProtocolsField } from '@/features/sharing/ProtocolsField'
import { SLUG_PATTERN, slugify } from '@/lib/slug'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/sharing/new')({
  loader: ({ context }) => context.queryClient.ensureQueryData(protocolsQuery),
  component: NewSharePage,
})

function NewSharePage() {
  const { project: projectSlug } = Route.useParams()
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/sharing" params={{ project: projectSlug }}>
            Data sharing
          </Link>
        }
        title="New share"
      />
      {canManage ? (
        <CreateShareForm projectSlug={projectSlug} />
      ) : (
        <p className="text-muted">Only the project owners create shares.</p>
      )}
    </>
  )
}

function CreateShareForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const create = useCreateShare(projectSlug)
  const [displayName, setDisplayName] = useState('')
  // null until the user edits the slug; until then it follows the display name.
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [description, setDescription] = useState('')
  const [protocols, setProtocols] = useState<ProtocolKind[]>(['http'])
  const slug = editedSlug ?? slugify(displayName)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    create.mutate(
      { slug, display_name: displayName, description, protocols },
      {
        onSuccess: (share) =>
          navigate({
            to: '/p/$project/sharing/$share',
            params: { project: projectSlug, share: share.slug },
          }),
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <label>
        Display name
        <input
          required
          maxLength={100}
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
        />
      </label>
      <label>
        Slug
        <input
          required
          pattern={SLUG_PATTERN}
          value={slug}
          onChange={(event) => setEditedSlug(event.target.value)}
        />
        <small className="text-muted">
          Part of its endpoints&apos; URLs: 3 to 40 lowercase letters, digits or dashes. It
          cannot be changed later.
        </small>
      </label>
      <label>
        Description
        <textarea
          rows={2}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </label>
      <ProtocolsField value={protocols} onChange={setProtocols} />
      <ErrorMessage error={create.error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={create.isPending}>
          {create.isPending ? 'Creating…' : 'Create share'}
        </Button>
        <Link
          to="/p/$project/sharing"
          params={{ project: projectSlug }}
          className={buttonStyles('quiet')}
        >
          Cancel
        </Link>
      </div>
    </Card>
  )
}
