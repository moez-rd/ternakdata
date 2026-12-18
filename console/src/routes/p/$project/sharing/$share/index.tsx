import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ApiError, type ProtocolKind, type Share } from '@/api/client'
import { useCanManageProject } from '@/features/projects/api'
import {
  consumersQuery,
  endpointsQuery,
  protocolsQuery,
  shareQuery,
  useAddConsumer,
  useDeleteShare,
  useRemoveConsumer,
  useRenameShare,
  useUpdateShare,
} from '@/features/sharing/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { DeleteForm } from '@/components/DeleteForm'
import { Details } from '@/components/ui/Details'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { ProtocolsField } from '@/features/sharing/ProtocolsField'
import { WhoCells } from '@/components/WhoCells'
import { useWhoFields } from '@/components/WhoFields'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/p/$project/sharing/$share/')({
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(shareQuery(params.project, params.share)),
        context.queryClient.ensureQueryData(endpointsQuery(params.project, params.share)),
        context.queryClient.ensureQueryData(consumersQuery(params.project, params.share)),
        context.queryClient.ensureQueryData(protocolsQuery),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: ShareNotFound,
  component: SharePage,
})

function SharePage() {
  const { project: projectSlug, share: slug } = Route.useParams()
  const { data: share } = useSuspenseQuery(shareQuery(projectSlug, slug))
  const navigate = useNavigate()
  const rename = useRenameShare(projectSlug, slug)
  const remove = useDeleteShare(projectSlug, slug)
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/sharing" params={{ project: projectSlug }}>
            Data sharing
          </Link>
        }
        title={share.display_name}
      />
      <ShareDetails share={share} />
      <EndpointsCard projectSlug={projectSlug} share={slug} />
      <ConsumersCard projectSlug={projectSlug} share={slug} />
      {canManage && (
        <>
          <SettingsCard projectSlug={projectSlug} share={share} />
          <DisplayNameForm displayName={share.display_name} rename={rename} />
          <DeleteForm
            noun="share"
            slug={slug}
            remove={remove}
            onDeleted={() =>
              navigate({ to: '/p/$project/sharing', params: { project: projectSlug } })
            }
          >
            <p>This deletes the share and its endpoints: its consumers can no longer read them.</p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function ShareDetails({ share }: { share: Share }) {
  const { data: protocols } = useSuspenseQuery(protocolsQuery)
  const enabled = protocols.filter((protocol) => share.protocols.includes(protocol.kind))

  return (
    <Card>
      {share.description && <p>{share.description}</p>}
      <Details>
        <dt>Slug</dt>
        <dd>
          <code>{share.slug}</code>
        </dd>
        <dt>Protocols</dt>
        <dd>
          {enabled.length === 0 ? (
            <span className="text-muted">None: nobody can read it until one is enabled</span>
          ) : (
            enabled.map((protocol) => (
              <div key={protocol.kind}>
                {protocol.title}
                <span className="text-muted">: {protocol.description}</span>
              </div>
            ))
          )}
        </dd>
        <dt>Created</dt>
        <dd>{formatDateTime(share.created_at)}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(share.updated_at)}</dd>
      </Details>
    </Card>
  )
}

function EndpointsCard({ projectSlug, share }: { projectSlug: string; share: string }) {
  const { data: endpoints } = useSuspenseQuery(endpointsQuery(projectSlug, share))
  const canManage = useCanManageProject(projectSlug)

  return (
    <Card>
      <div className="flex items-center justify-between gap-4">
        <h2>Query endpoints</h2>
        {canManage && (
          <Link
            to="/p/$project/sharing/$share/endpoints/new"
            params={{ project: projectSlug, share }}
            className={buttonStyles()}
          >
            <Icon name="plus" />
            New endpoint
          </Link>
        )}
      </div>
      <p className="text-muted">
        Each runs a fixed query with the values its caller gives for its parameters, and answers its
        rows.
      </p>
      {endpoints.length === 0 ? (
        <EmptyState
          title="No endpoints"
          action={
            canManage && (
              <Link to="/p/$project/sharing/$share/endpoints/new" params={{ project: projectSlug, share }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                New endpoint
              </Link>
            )
          }
        >
          {!canManage && 'The project owners create them.'}
        </EmptyState>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Parameters</th>
              <th>Most rows</th>
            </tr>
          </thead>
          <tbody>
            {endpoints.map((endpoint) => (
              <tr key={endpoint.id}>
                <td>
                  <Link
                    to="/p/$project/sharing/$share/endpoints/$endpoint"
                    params={{ project: projectSlug, share, endpoint: endpoint.slug }}
                  >
                    {endpoint.display_name}
                  </Link>
                  {endpoint.description && <div className="text-muted">{endpoint.description}</div>}
                </td>
                <td>
                  {endpoint.parameters.length === 0 ? (
                    <span className="text-muted">none</span>
                  ) : (
                    endpoint.parameters.map((parameter, index) => (
                      <span key={parameter.name}>
                        {index > 0 && ', '}
                        <code>{parameter.name}</code>
                      </span>
                    ))
                  )}
                </td>
                <td>{endpoint.max_rows.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  )
}

function ConsumersCard({ projectSlug, share }: { projectSlug: string; share: string }) {
  const { data: consumers } = useSuspenseQuery(consumersQuery(projectSlug, share))
  const canManage = useCanManageProject(projectSlug)
  const remove = useRemoveConsumer(projectSlug, share)

  return (
    <Card>
      <h2>Consumers</h2>
      <p className="text-muted">
        Who may read this share besides the project&apos;s members: people, or apps with a service
        account. They see its endpoints and how to call them, not their queries, and nothing else of
        the project.
        {!canManage && ' The project owners add them.'}
      </p>
      {consumers.length === 0 ? (
        <p className="text-muted">Nobody outside the project yet.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th>Since</th>
              {canManage && <th aria-label="Actions" />}
            </tr>
          </thead>
          <tbody>
            {consumers.map((consumer) => (
              <tr key={consumer.user_id}>
                <WhoCells who={consumer} />
                <td>{formatDateTime(consumer.added_at)}</td>
                {canManage && (
                  <td>
                    <Button
                      type="button"
                      variant="quiet"
                      size="sm"
                      disabled={remove.isPending}
                      onClick={() => remove.mutate(consumer.user_id)}
                    >
                      Remove
                    </Button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ErrorMessage error={remove.error} />
      {canManage && <AddConsumerForm projectSlug={projectSlug} share={share} />}
    </Card>
  )
}

function AddConsumerForm({ projectSlug, share }: { projectSlug: string; share: string }) {
  const add = useAddConsumer(projectSlug, share)
  const { who, fields, reset } = useWhoFields()

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    add.mutate(who, { onSuccess: reset })
  }

  return (
    <form onSubmit={onSubmit}>
      <h3>Add a consumer</h3>
      {fields}
      <ErrorMessage error={add.error} />
      <Button type="submit" disabled={add.isPending}>
        {add.isPending ? 'Adding…' : 'Add consumer'}
      </Button>
    </form>
  )
}

function SettingsCard({ projectSlug, share }: { projectSlug: string; share: Share }) {
  const update = useUpdateShare(projectSlug, share.slug)
  const [editing, setEditing] = useState(false)
  const [description, setDescription] = useState(share.description)
  const [protocols, setProtocols] = useState<ProtocolKind[]>(share.protocols)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate({ description, protocols }, { onSuccess: () => setEditing(false) })
  }

  if (!editing) {
    return (
      <Card>
        <h2>Settings</h2>
        <p className="text-muted">Change the description, or the protocols it is read over.</p>
        <Button
          type="button"
          onClick={() => {
            setDescription(share.description)
            setProtocols(share.protocols)
            setEditing(true)
          }}
        >
          Change settings
        </Button>
      </Card>
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Settings</h2>
      <label>
        Description
        <textarea
          rows={2}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </label>
      <ProtocolsField value={protocols} onChange={setProtocols} />
      <ErrorMessage error={update.error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={update.isPending}>
          {update.isPending ? 'Saving…' : 'Save settings'}
        </Button>
        <Button
          type="button"
          variant="quiet"
          onClick={() => {
            update.reset()
            setEditing(false)
          }}
        >
          Cancel
        </Button>
      </div>
    </Card>
  )
}

function ShareNotFound() {
  const { project: projectSlug, share: slug } = Route.useParams()

  return (
    <Card>
      <h2>Share not found</h2>
      <p>
        There is no share with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/sharing" params={{ project: projectSlug }}>
        Back to data sharing
      </Link>
    </Card>
  )
}
