import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { ProtocolKind, Share } from '@/api/client'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Details } from '@/components/ui/Details'
import { useCanManageProject } from '@/features/projects/api'
import { shareQuery, useRenameShare, useUpdateShare } from '@/features/sharing/api'
import { ProtocolsField } from '@/features/sharing/ProtocolsField'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/sharing/$share/_tabs/settings')({
  component: ShareSettings,
})

function ShareSettings() {
  const { project, share: slug } = Route.useParams()
  const { data: share } = useSuspenseQuery(shareQuery(project, slug))
  const canManage = useCanManageProject(project)
  const rename = useRenameShare(project, slug)

  if (!canManage) {
    return <p className="m-0 text-muted">Only the project owners change a share.</p>
  }

  return (
    <div className="flex max-w-[40rem] flex-col gap-4">
      <Details>
        <dt>Slug</dt>
        <dd>
          <code>{share.slug}</code>
        </dd>
        <dt>Created</dt>
        <dd>{formatDateTime(share.created_at)}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(share.updated_at)}</dd>
      </Details>
      <SettingsForm project={project} share={share} />
      <DisplayNameForm displayName={share.display_name} rename={rename} />
    </div>
  )
}

function SettingsForm({ project, share }: { project: string; share: Share }) {
  const update = useUpdateShare(project, share.slug)
  const [description, setDescription] = useState(share.description)
  const [protocols, setProtocols] = useState<ProtocolKind[]>(share.protocols)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      { description, protocols },
      {
        onSuccess: (saved) => {
          setDescription(saved.description)
          setProtocols(saved.protocols)
        },
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Settings</h2>
      <label className="max-w-none">
        Description
        <textarea
          rows={2}
          maxLength={2000}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </label>
      <ProtocolsField value={protocols} onChange={setProtocols} />
      {update.isSuccess && !update.isPending && (
        <Banner tone="ok" role="status" className="mb-2" onDismiss={() => update.reset()}>
          Settings saved.
        </Banner>
      )}
      <ErrorMessage error={update.error} />
      <div>
        <Button type="submit" disabled={update.isPending}>
          {update.isPending ? 'Saving…' : 'Save settings'}
        </Button>
      </div>
    </Card>
  )
}
