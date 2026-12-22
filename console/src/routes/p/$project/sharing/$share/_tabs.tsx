import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, Outlet, useNavigate } from '@tanstack/react-router'
import { Icon } from '@/components/Icon'
import { DetailPage } from '@/components/templates/DetailPage'
import { Banner } from '@/components/ui/Banner'
import { useCanManageProject } from '@/features/projects/api'
import {
  consumersQuery,
  endpointsQuery,
  protocolsQuery,
  shareQuery,
  useDeleteShare,
} from '@/features/sharing/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { createdSearch } from '@/lib/created'
import { buttonStyles } from '@/lib/styles'

// A share: Endpoints, Consumers, and for owners Settings, each tab a route.
export const Route = createFileRoute('/p/$project/sharing/$share/_tabs')({
  validateSearch: createdSearch,
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(endpointsQuery(params.project, params.share)),
      context.queryClient.ensureQueryData(consumersQuery(params.project, params.share)),
    ]),
  component: SharePage,
})

function SharePage() {
  const { project, share: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created } = Route.useSearch()
  const { data: share } = useSuspenseQuery(shareQuery(project, id))
  const { data: protocols } = useSuspenseQuery(protocolsQuery)
  const { data: endpoints } = useSuspenseQuery(endpointsQuery(project, id))
  const { data: consumers } = useSuspenseQuery(consumersQuery(project, id))
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  const remove = useDeleteShare(project, id)
  const enabledProtocols = protocols.filter((p) => share.protocols.includes(p.kind))
  const params = { project, share: id }

  return (
    <DetailPage
      kind="Share"
      breadcrumb={[
        projectCrumb,
        { label: 'Data sharing', to: '/p/$project/sharing', params: { project } },
        { label: share.display_name },
      ]}
      title={share.display_name}
      summary={
        <>
          {share.description && <>{share.description} · </>}
          {enabledProtocols.length > 0
            ? enabledProtocols.map((p) => p.title).join(', ')
            : 'No protocols enabled'}
        </>
      }
      action={
        canManage && (
          <Link
            to="/p/$project/sharing/$share/endpoints/new"
            params={{ project, share: id }}
            className={buttonStyles()}
          >
            <Icon name="plus" />
            Create endpoint
          </Link>
        )
      }
      remove={
        canManage
          ? {
              noun: 'share',
              name: share.display_name,
              remove,
              onDeleted: () => void navigate({ to: '/p/$project/sharing', params: { project } }),
              children: (
                <p>
                  This deletes the share and its endpoints: its consumers can no longer read them.
                </p>
              ),
            }
          : undefined
      }
      tabs={[
        {
          label: 'Endpoints',
          to: '/p/$project/sharing/$share',
          params,
          count: endpoints.length,
        },
        {
          label: 'Consumers',
          to: '/p/$project/sharing/$share/consumers',
          params,
          count: consumers.length,
        },
        ...(canManage
          ? [{ label: 'Settings', to: '/p/$project/sharing/$share/settings' as const, params }]
          : []),
      ]}
    >
      {created && (
        <Banner
          tone="ok"
          role="status"
          className="mb-0"
          onDismiss={() => void navigate({ to: '.', search: {}, replace: true })}
        >
          Created share <strong>{share.display_name}</strong>.
        </Banner>
      )}
      <Outlet />
    </DetailPage>
  )
}
