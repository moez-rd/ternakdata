import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { User } from '@/api/client'
import { meQuery } from '@/api/me'
import { Avatar } from '@/components/Avatar'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Checkbox'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
import {
  useRegisterUser,
  useRemoveUser,
  usersQuery,
  useSetPlatformAdmin,
} from '@/features/users/api'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/users')({
  staticData: { template: true },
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
      <div className="flex flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={[{ label: 'Users' }]} title="Users" />
        <EmptyState
          title="Platform admins only"
          action={
            <Link to="/projects" className={buttonStyles('quiet')}>
              Back to projects
            </Link>
          }
        >
          Only platform admins manage users.
        </EmptyState>
      </div>
    )
  }
  return <UserList myId={me.user_id ?? null} />
}

function UserList({ myId }: { myId: string | null }) {
  const { data: users } = useSuspenseQuery(usersQuery())
  const setAdmin = useSetPlatformAdmin()
  const remove = useRemoveUser()
  const [registering, setRegistering] = useState(false)
  const [registered, setRegistered] = useState<string | null>(null)

  const columns: ListColumn<User>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '28%',
      sortValue: (user) => user.display_name ?? user.email,
      cell: (user) => (
        <span className="inline-flex flex-wrap items-center gap-2">
          <Avatar
            name={user.display_name ?? user.email ?? '?'}
            picture={user.picture}
            size="sm"
            muted={user.pending}
          />
          <span>{user.display_name ?? <span className="text-muted">Not logged in yet</span>}</span>
          {user.pending && <Badge tone="warn">invited</Badge>}
        </span>
      ),
    },
    {
      header: 'Email',
      width: '28%',
      sortValue: (user) => user.email,
      cell: (user) => user.email,
    },
    {
      header: 'Platform admin',
      width: '16%',
      sortValue: (user) => (user.is_platform_admin ? 1 : 0),
      cell: (user) => {
        const isMe = user.id === myId
        return (
          <Checkbox
            aria-label={`Platform admin for ${user.email}`}
            checked={user.is_platform_admin}
            // You cannot take the role away from yourself: someone must keep it.
            disabled={isMe || setAdmin.isPending}
            onCheckedChange={(isPlatformAdmin) =>
              setAdmin.mutate({ userId: user.id, isPlatformAdmin })
            }
          />
        )
      },
    },
    {
      header: 'Registered',
      width: '18%',
      sortValue: (user) => user.created_at,
      cell: (user) => (
        <span className="whitespace-nowrap tabular-nums">{formatDateTime(user.created_at)}</span>
      ),
    },
    {
      header: 'Actions',
      cell: (user) =>
        user.id !== myId && (
          <Button
            type="button"
            variant="quiet"
            size="sm"
            disabled={remove.isPending}
            onClick={() => remove.mutate(user.id)}
          >
            Remove
          </Button>
        ),
    },
  ]

  return (
    <>
      <ListPage
        breadcrumb={[{ label: 'Users' }]}
        title="Users"
        action={
          <Button type="button" onClick={() => setRegistering(true)}>
            <Icon name="plus" />
            Register user
          </Button>
        }
        banner={
          (registered || setAdmin.error || remove.error) && (
            <div className="flex flex-col gap-2">
              {registered && (
                <Banner
                  tone="ok"
                  role="status"
                  className="mb-0"
                  onDismiss={() => setRegistered(null)}
                >
                  Registered <strong>{registered}</strong>.
                </Banner>
              )}
              <ErrorMessage error={setAdmin.error ?? remove.error} />
            </div>
          )
        }
        noun={['user', 'users']}
        rows={users}
        columns={columns}
        rowKey={(user) => user.id}
        filterText={(user) => `${user.display_name ?? ''} ${user.email}`}
        filterPlaceholder="Filter by name or email"
        initialSort={{ column: 3, direction: 'descending' }}
        empty={
          <EmptyState
            title="No users yet"
            action={
              <Button type="button" variant="quiet" onClick={() => setRegistering(true)}>
                <Icon name="plus" />
                Register user
              </Button>
            }
          >
            Only registered people get in.
          </EmptyState>
        }
      />
      <RegisterUserDialog
        open={registering}
        onOpenChange={setRegistering}
        onRegistered={setRegistered}
      />
    </>
  )
}

function RegisterUserDialog({
  open,
  onOpenChange,
  onRegistered,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onRegistered: (email: string) => void
}) {
  const register = useRegisterUser()
  const [email, setEmail] = useState('')
  const [isPlatformAdmin, setIsPlatformAdmin] = useState(false)

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setEmail('')
      setIsPlatformAdmin(false)
      register.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Register user"
        description="They get in at their first login, once the identity provider has verified it."
      >
        <DialogForm
          submit="Register user"
          pending="Registering…"
          error={register.error}
          isPending={register.isPending}
          onSubmit={() =>
            register.mutate(
              { email, is_platform_admin: isPlatformAdmin },
              {
                onSuccess: () => {
                  const savedEmail = email
                  handleOpenChange(false)
                  onRegistered(savedEmail)
                },
              },
            )
          }
        >
          <Field>
            <FieldLabel>Email</FieldLabel>
            <FieldInput
              required
              type="email"
              autoComplete="off"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
            <FieldDescription>
              Project owners can also invite people on their project&apos;s Members page.
            </FieldDescription>
          </Field>
          <Checkbox checked={isPlatformAdmin} onCheckedChange={setIsPlatformAdmin}>
            Platform admin
          </Checkbox>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}
