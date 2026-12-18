import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { sharedWithMeQuery } from '@/features/sharing/api'
import { Card } from '@/components/ui/Card'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/shared/')({
  loader: ({ context }) => context.queryClient.ensureQueryData(sharedWithMeQuery()),
  component: SharedPage,
})

function SharedPage() {
  const { data: shares } = useSuspenseQuery(sharedWithMeQuery())

  return (
    <>
      <h1>Shared with me</h1>
      <p className="text-muted">
        Shares the owners of a project have given you: call their endpoints here, or from a script
        or an app with your token.
      </p>
      {shares.length === 0 && <EmptyState title="Nothing shared with you" />}
      {shares.map((share) => (
        <Card key={`${share.project}/${share.slug}`}>
          <h2>{share.display_name}</h2>
          <p className="text-muted">
            Share <code>{share.slug}</code> of project <code>{share.project}</code>
            {share.description && `: ${share.description}`}
          </p>
          {share.endpoints.length === 0 ? (
            <p className="text-muted">No endpoints yet.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Endpoint</th>
                  <th>Parameters</th>
                </tr>
              </thead>
              <tbody>
                {share.endpoints.map((endpoint) => (
                  <tr key={endpoint.slug}>
                    <td>
                      <Link
                        to="/shared/$project/$share/$endpoint"
                        params={{
                          project: share.project,
                          share: share.slug,
                          endpoint: endpoint.slug,
                        }}
                      >
                        {endpoint.display_name}
                      </Link>
                      {endpoint.description && (
                        <div className="text-muted">{endpoint.description}</div>
                      )}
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
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      ))}
    </>
  )
}
