import { useQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import { ApiError, type Authorization } from '@/api/client'
import { meQuery } from '@/api/me'
import { authorizationQuery, useDecide } from '@/features/oauth/api'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Logo } from '@/components/Logo'
import { Button } from '@/components/ui/Button'
import { Details } from '@/components/ui/Details'
import { Banner } from '@/components/ui/Banner'

interface AuthorizeSearch {
  request?: string
  error?: string
}

export const Route = createFileRoute('/authorize')({
  validateSearch: (search: Record<string, unknown>): AuthorizeSearch => ({
    request: typeof search.request === 'string' ? search.request : undefined,
    error: typeof search.error === 'string' ? search.error : undefined,
  }),
  component: AuthorizePage,
})

/**
 * The consent page of an AI agent's sign-in (/oauth/authorize sends the browser here),
 * or why the agent cannot sign in when it cannot be told itself.
 */
function AuthorizePage() {
  const { request, error } = Route.useSearch()

  return (
    <main className="grid min-h-screen place-items-center px-6 py-12">
      <div className="w-full max-w-md">
        <Logo className="mb-8 h-8" />
        {request ? <Consent id={request} /> : <CannotSignIn reason={error} />}
      </div>
    </main>
  )
}

function CannotSignIn({ reason }: { reason?: string }) {
  return (
    <>
      <h1 className="mb-2 text-2xl font-semibold">The app cannot sign in</h1>
      <Banner tone="fail" role="alert">
        {reason ?? 'The sign-in request is incomplete.'}
      </Banner>
      <p className="text-muted">
        Nothing was shared with it. Tell whoever makes the app, or a platform administrator.
      </p>
      <Link to="/projects">Go to the console</Link>
    </>
  )
}

function Consent({ id }: { id: string }) {
  const authorization = useQuery(authorizationQuery(id))
  const { data: me } = useQuery(meQuery())

  if (authorization.isPending) {
    return <p className="text-muted">Loading…</p>
  }
  if (authorization.isError) {
    if (authorization.error instanceof ApiError && authorization.error.status === 404) {
      return (
        <>
          <h1 className="mb-2 text-2xl font-semibold">This sign-in has expired</h1>
          <p className="text-muted">
            It was answered already, or waited too long. Start signing in again from the app.
          </p>
        </>
      )
    }
    return <ErrorMessage error={authorization.error} />
  }
  return <Ask authorization={authorization.data} who={me?.display_name ?? me?.email} />
}

function Ask({ authorization, who }: { authorization: Authorization; who?: string | null }) {
  const decide = useDecide(authorization.id)
  // Left for the app: the page stays as it is until the browser is there.
  const leaving = decide.isPending || decide.isSuccess

  return (
    <>
      <h1 className="mb-2 text-2xl font-semibold">Connect {authorization.client_name}?</h1>
      <p>
        It will use Ternakdata&apos;s MCP server as you{who && <>, {who}</>}: it may read and change
        what you may in your projects and collections. Disconnect it any time under Connected apps.
      </p>
      {!authorization.registered && (
        <Banner tone="warn">
          The app names itself. Ternakdata only knows that it is served from{' '}
          <strong>{new URL(authorization.client_id).host}</strong>: connect it only if you started
          this sign-in from that app.
        </Banner>
      )}
      <Details className="mb-6">
        <Row label="App">
          {authorization.registered ? (
            'Registered by a platform administrator'
          ) : (
            <code>{authorization.client_id}</code>
          )}
        </Row>
        <Row label="Returns to">
          <code>{authorization.redirect_uri}</code>
        </Row>
      </Details>
      <ErrorMessage error={decide.error} />
      <div className="flex gap-3">
        <Button type="button" disabled={leaving} onClick={() => decide.mutate(true)}>
          {leaving && decide.variables ? 'Connecting…' : 'Connect'}
        </Button>
        <Button
          type="button"
          variant="quiet"
          disabled={leaving}
          onClick={() => decide.mutate(false)}
        >
          Cancel
        </Button>
      </div>
    </>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  )
}
