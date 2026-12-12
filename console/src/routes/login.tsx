import { createFileRoute } from '@tanstack/react-router'
import { Logo } from '@/components/Logo'
import { Notice } from '@/components/ui/Notice'
import { buttonStyles } from '@/lib/styles'

// What the control plane sends the browser here with (`state`): the Outcome values in
// control-plane/src/control_plane/auth/router.py. Anything else shows no message.
const MESSAGES: Record<string, { text: string; warn: boolean }> = {
  'signed-out': { text: 'You are signed out.', warn: false },
  'no-access': {
    text: 'Your account is not registered in Ternakdata. Ask a platform administrator to add you, or sign in with another account.',
    warn: true,
  },
  cancelled: { text: 'Sign-in was cancelled.', warn: false },
  expired: {
    text: 'Sign-in took too long, or was started in another browser. Try again.',
    warn: true,
  },
  failed: {
    text: 'Sign-in failed. Try again, or ask a platform administrator to check the control plane log.',
    warn: true,
  },
}

interface LoginSearch {
  next?: string
  state?: string
}

export const Route = createFileRoute('/login')({
  validateSearch: (search: Record<string, unknown>): LoginSearch => ({
    next: typeof search.next === 'string' ? search.next : undefined,
    state: typeof search.state === 'string' ? search.state : undefined,
  }),
  component: LoginPage,
})

/**
 * Where people sign in: the console shows it instead of its pages when a request is not
 * signed in, and the control plane sends the browser here after signing out or a failed
 * sign-in. Signing in itself happens at the IdP (/auth/login).
 */
function LoginPage() {
  const { next, state } = Route.useSearch()
  const message = state ? MESSAGES[state] : undefined
  const signIn = next ? `/auth/login?${new URLSearchParams({ next })}` : '/auth/login'

  return (
    <main className="grid min-h-screen place-items-center px-6 py-12">
      <div className="w-full max-w-sm">
        <Logo className="mb-8 h-8" />
        <h1 className="mb-2 text-2xl font-semibold">Sign in</h1>
        <p className="mb-6 text-muted">Use the account a Ternakdata administrator registered.</p>
        {message &&
          (message.warn ? (
            <Notice icon="warning" role="alert">
              {message.text}
            </Notice>
          ) : (
            <p className="mb-4" role="status">
              {message.text}
            </p>
          ))}
        <a href={signIn} className={buttonStyles('primary', 'w-full')}>
          {state === 'no-access' ? 'Sign in with another account' : 'Sign in'}
        </a>
      </div>
    </main>
  )
}
