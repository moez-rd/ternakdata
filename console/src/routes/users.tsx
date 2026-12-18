import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { meQuery } from '@/api/me'
import { usersQuery, useRegisterUser, useRemoveUser, useSetPlatformAdmin } from '@/features/users/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Checkbox } from '@/components/ui/Checkbox'
import { ErrorMessage } from '@/components/ErrorMessage'
import { formatDateTime } from '@/lib/format'
import { Badge } from '@/components/ui/Badge'
import { toast } from '@/lib/toast'

export const Route = createFileRoute('/users')({
  loader: async ({ context }) => {
    const me = await context.queryClient.ensureQueryData(meQuery())
    if (me.is_platform_admin) {
      await context.queryClient.ensureQueryData(usersQuery())
    }
  },
  component: UsersPage,
})

function UsersPage() {
  const { data: me } = useSuspenseQuery(meQuery())
  if (!me.is_platform_admin) {
    return (
      <Card>
        <h2>Users</h2>
        <p>Only platform admins manage users.</p>
        <Link to="/projects">Back to projects</Link>
      </Card>
    )
  }
  return <UserList myId={me.user_id ?? null} />
}

function UserList({ myId }: { myId: string | null }) {
  const { data: users } = useSuspenseQuery(usersQuery())
  const setAdmin = useSetPlatformAdmin()
  const remove = useRemoveUser()

  return (
    <>
      <h1>Users</h1>
      <p className="text-muted">
        Only registered people get in. Platform admins register them and create projects; who may
        work in a project is set on its Members page, where owners can invite people too. Apps, jobs
        and AI agents get in as service accounts.
      </p>
      <table>
        <thead>
          <tr>
            <th>Name</th>
            <th>Email</th>
            <th>Platform admin</th>
            <th>Registered</th>
            <th aria-label="Actions" />
          </tr>
        </thead>
        <tbody>
          {users.map((user) => {
            const isMe = user.id === myId
            return (
              <tr key={user.id}>
                <td>
                  {user.display_name ?? <span className="text-muted">Not logged in yet</span>}{' '}
                  {user.pending && <Badge tone="warn">invited</Badge>}
                </td>
                <td>{user.email}</td>
                <td>
                  <Checkbox
                    aria-label="Platform admin"
                    checked={user.is_platform_admin}
                    // You cannot take the role away from yourself: someone must keep it.
                    disabled={isMe || setAdmin.isPending}
                    onCheckedChange={(isPlatformAdmin) =>
                      setAdmin.mutate({ userId: user.id, isPlatformAdmin })
                    }
                  />
                </td>
                <td>{formatDateTime(user.created_at)}</td>
                <td>
                  {!isMe && (
                    <Button
                      type="button"
                      variant="quiet"
                      size="sm"
                      disabled={remove.isPending}
                      onClick={() => remove.mutate(user.id)}
                    >
                      Remove
                    </Button>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <ErrorMessage error={setAdmin.error ?? remove.error} />
      <RegisterUserForm />
    </>
  )
}

function RegisterUserForm() {
  const register = useRegisterUser()
  const [email, setEmail] = useState('')
  const [isPlatformAdmin, setIsPlatformAdmin] = useState(false)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    register.mutate(
      { email, is_platform_admin: isPlatformAdmin },
      {
        onSuccess: () => {
          setEmail('')
          setIsPlatformAdmin(false)
          toast.add({ title: 'User registered.' })
        },
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Register a user</h2>
      <label>
        Email
        <input
          required
          type="email"
          autoComplete="off"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <small className="text-muted">
          They get in at their first login, once the identity provider has verified it.
        </small>
      </label>
      <Checkbox checked={isPlatformAdmin} onCheckedChange={setIsPlatformAdmin}>
        Platform admin
      </Checkbox>
      <ErrorMessage error={register.error} />
      <Button type="submit" disabled={register.isPending}>
        {register.isPending ? 'Registering…' : 'Register user'}
      </Button>
    </Card>
  )
}
