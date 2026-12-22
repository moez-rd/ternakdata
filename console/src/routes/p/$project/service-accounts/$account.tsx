import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError, type ServiceAccountDetail } from '@/api/client'
import { meQuery } from '@/api/me'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { AsideSection, DetailPage } from '@/components/templates/DetailPage'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { MenuItem } from '@/components/ui/Menu'
import { Properties, Property } from '@/components/ui/Properties'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { copyPath } from '@/features/catalogs/copyPath'
import { canManageProject, membersQuery, useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { AccountUsers } from '@/features/service-accounts/AccountUsers'
import {
  accountUsersQuery,
  serviceAccountQuery,
  tokensQuery,
  useDeleteServiceAccount,
  useUpdateServiceAccount,
} from '@/features/service-accounts/api'
import { CreateTokenDialog, EditServiceAccountDialog } from '@/features/service-accounts/dialogs'
import { NewTokenBanner, Tokens } from '@/features/service-accounts/Tokens'
import { doneSearch } from '@/lib/done'
import { formatDateTime } from '@/lib/format'
import { toast } from '@/lib/toast'

export const Route = createFileRoute('/p/$project/service-accounts/$account')({
  staticData: { template: true },
  validateSearch: doneSearch,
  loader: async ({ context: { queryClient }, params: { project, account } }) => {
    try {
      const [me, members] = await Promise.all([
        queryClient.ensureQueryData(meQuery()),
        queryClient.ensureQueryData(membersQuery(project)),
        queryClient.ensureQueryData(serviceAccountQuery(project, account)),
        queryClient.ensureQueryData(accountUsersQuery(project, account)),
      ])
      if (canManageProject(me, members)) {
        await queryClient.ensureQueryData(tokensQuery(project, account))
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: ServiceAccountNotFound,
  component: ServiceAccountPage,
})

function ServiceAccountPage() {
  const { project, account: id } = Route.useParams()
  const { created } = Route.useSearch()
  const projectCrumb = useProjectCrumb(project)
  const { data: account } = useSuspenseQuery(serviceAccountQuery(project, id))
  const canManage = useCanManageProject(project)
  const navigate = useNavigate()
  const update = useUpdateServiceAccount(project, id)
  const remove = useDeleteServiceAccount(project, id)
  const [editing, setEditing] = useState(false)
  const [creatingToken, setCreatingToken] = useState(false)
  const [newToken, setNewToken] = useState<string | null>(null)

  function toggleEnabled() {
    update.mutate(
      { enabled: !account.enabled },
      {
        onSuccess: ({ name, enabled }) =>
          toast.add({ title: `${enabled ? 'Enabled' : 'Disabled'} service account ${name}.` }),
      },
    )
  }

  return (
    <DetailPage
      kind="Service account"
      breadcrumb={[
        projectCrumb,
        { label: 'Service accounts', to: '/p/$project/service-accounts', params: { project } },
        { label: account.name },
      ]}
      title={account.name}
      badge={!account.enabled && <Badge>disabled</Badge>}
      edit={canManage ? () => setEditing(true) : undefined}
      action={
        canManage && (
          <Button type="button" onClick={() => setCreatingToken(true)}>
            <Icon name="plus" />
            Create token
          </Button>
        )
      }
      menu={
        canManage && (
          <MenuItem disabled={update.isPending} onClick={toggleEnabled}>
            {account.enabled ? 'Disable service account' : 'Enable service account'}
          </MenuItem>
        )
      }
      remove={
        canManage
          ? {
              noun: 'service account',
              name: account.name,
              remove,
              onDeleted: () =>
                void navigate({ to: '/p/$project/service-accounts', params: { project } }),
              children: (
                <p>
                  This deletes the service account: its tokens stop working at once, and it leaves
                  the project and every collection given to it. While targets or query endpoints
                  run as it, it cannot be deleted.
                </p>
              ),
            }
          : undefined
      }
      banner={
        (created || newToken || !account.enabled || update.error) && (
          <>
            <ErrorMessage error={update.error} />
            {!account.enabled && (
              <Banner tone="warn" className="mb-0">
                This service account is disabled: all its tokens are refused, and what runs as it
                does not run. Once it is enabled, tokens not revoked or expired work again.
              </Banner>
            )}
            {created && (
              <Banner
                tone="ok"
                role="status"
                className="mb-0"
                onDismiss={() => void navigate({ to: '.', search: {}, replace: true })}
              >
                Created service account <strong>{account.name}</strong>.
              </Banner>
            )}
            {newToken && <NewTokenBanner token={newToken} onDismiss={() => setNewToken(null)} />}
          </>
        )
      }
      aside={
        <AsideSection title="About">
          <Properties>
            <Property label="ID" note="The owners of any project give it a collection by this ID.">
              <span className="inline-flex items-center gap-1">
                <code>{account.id}</code>
                <Button
                  type="button"
                  variant="quiet"
                  size="sm"
                  iconOnly
                  aria-label="Copy ID"
                  onClick={() => copyPath(account.id, 'ID')}
                >
                  <Icon name="copy" />
                </Button>
              </span>
            </Property>
            <Property label="Role">Member of this project</Property>
            <Property label="Created">{formatDateTime(account.created_at)}</Property>
          </Properties>
        </AsideSection>
      }
    >
      {canManage && <Tokens project={project} account={id} />}
      <AccountUsers project={project} account={id} canManage={canManage} />
      <Targets project={project} targets={account.targets} />
      <Endpoints project={project} endpoints={account.endpoints} />
      <Collections project={project} collections={account.collections} />
      {canManage && (
        <>
          <EditServiceAccountDialog
            project={project}
            account={account}
            open={editing}
            onOpenChange={setEditing}
          />
          <CreateTokenDialog
            project={project}
            account={id}
            open={creatingToken}
            onOpenChange={setCreatingToken}
            onCreated={setNewToken}
          />
        </>
      )}
    </DetailPage>
  )
}

/** The ingestions and transformations that run as it. */
function Targets({
  project,
  targets,
}: {
  project: string
  targets: ServiceAccountDetail['targets']
}) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="m-0">Targets</h2>
      <p className="m-0 text-muted">The ingestions and transformations that run as it.</p>
      {targets.length === 0 ? (
        <EmptyState title="No targets yet">
          An owner picks it as the account of an ingestion or a transformation.
        </EmptyState>
      ) : (
        <Table>
          <TableHead>
            <TableRow>
              <TableColumnHeader>Target</TableColumnHeader>
              <TableColumnHeader>Kind</TableColumnHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {targets.map(({ kind, id, display_name: name }) => (
              <TableRow key={id}>
                <TableRowHeader>
                  {kind === 'ingestion' ? (
                    <Link to="/p/$project/ingestions/$ingestion" params={{ project, ingestion: id }}>
                      {name}
                    </Link>
                  ) : (
                    <Link
                      to="/p/$project/transformations/$transformation"
                      params={{ project, transformation: id }}
                    >
                      {name}
                    </Link>
                  )}
                </TableRowHeader>
                <TableCell>{kind}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  )
}

/** The query endpoints that run as it. */
function Endpoints({
  project,
  endpoints,
}: {
  project: string
  endpoints: ServiceAccountDetail['endpoints']
}) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="m-0">Query endpoints</h2>
      <p className="m-0 text-muted">The query endpoints whose calls run as it.</p>
      {endpoints.length === 0 ? (
        <EmptyState title="No query endpoints yet">
          An owner picks it as the account of a query endpoint.
        </EmptyState>
      ) : (
        <Table>
          <TableHead>
            <TableRow>
              <TableColumnHeader>Query endpoint</TableColumnHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {endpoints.map(({ id, display_name: name }) => (
              <TableRow key={id}>
                <TableRowHeader>
                  <Link
                    to="/p/$project/sharing/endpoints/$endpoint"
                    params={{ project, endpoint: id }}
                  >
                    {name}
                  </Link>
                </TableRowHeader>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  )
}

/** The collections given to it. Those of other projects have no link: the reader may not be in
 * them. */
function Collections({
  project,
  collections,
}: {
  project: string
  collections: ServiceAccountDetail['collections']
}) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="m-0">Collections</h2>
      <p className="m-0 text-muted">What it may read besides this project.</p>
      {collections.length === 0 ? (
        <EmptyState title="No collections yet">
          The owners of a project add it on a collection&apos;s Consumers tab, by its ID.
        </EmptyState>
      ) : (
        <Table>
          <TableHead>
            <TableRow>
              <TableColumnHeader>Collection</TableColumnHeader>
              <TableColumnHeader>Project</TableColumnHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {collections.map(({ project: owner, collection }) => (
              <TableRow key={collection.id}>
                <TableRowHeader>
                  {owner.id === project ? (
                    <Link
                      to="/p/$project/sharing/collections/$collection"
                      params={{ project, collection: collection.id }}
                    >
                      {collection.display_name}
                    </Link>
                  ) : (
                    collection.display_name
                  )}
                </TableRowHeader>
                <TableCell>{owner.display_name}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  )
}

function ServiceAccountNotFound() {
  const { account: id } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Service account</h1>
      <EmptyState title="Service account not found" className="m-8">
        There is no service account with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
