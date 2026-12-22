import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import type { Member, ProjectRole } from '@/api/client'
import { meQuery } from '@/api/me'
import { Avatar } from '@/components/Avatar'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { EmptyState } from '@/components/ui/EmptyState'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import {
  membersQuery,
  useAddMember,
  useCanManageProject,
  useChangeRole,
  useRemoveMember,
} from '@/features/projects/api'

export const Route = createFileRoute('/p/$project/members')({
  staticData: { template: true },
  component: MembersPage,
})

const ROLES: { value: ProjectRole; label: string }[] = [
  { value: 'owner', label: 'Owner' },
  { value: 'member', label: 'Member' },
]

function MembersPage() {
  const { project } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { data: members } = useSuspenseQuery(membersQuery(project))
  const { data: me } = useSuspenseQuery(meQuery())
  const canManage = useCanManageProject(project)
  const navigate = useNavigate()
  const changeRole = useChangeRole(project)
  const remove = useRemoveMember(project)
  const [adding, setAdding] = useState(false)
  const [addedLabel, setAddedLabel] = useState<string | null>(null)

  function onRemove(member: Member) {
    remove.mutate(member.user_id, {
      // Leaving a project you are not an admin of takes it away from you.
      onSuccess: () => {
        if (member.user_id === me.user_id && !me.is_platform_admin) {
          void navigate({ to: '/projects' })
        }
      },
    })
  }

  const columns: ListColumn<Member>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '34%',
      sortValue: (member) => member.service_account?.name ?? member.display_name ?? member.email ?? '',
      cell: (member) =>
        member.service_account ? (
          <span className="inline-flex items-center gap-2">
            <span
              aria-hidden="true"
              className="grid size-6 shrink-0 place-items-center rounded-full bg-neutral-bg text-muted"
            >
              <Icon name="service-accounts" size={14} />
            </span>
            <Link
              to="/p/$project/service-accounts/$account"
              params={{ project, account: member.service_account.id }}
            >
              {member.service_account.name}
            </Link>
          </span>
        ) : (
          <span className="inline-flex flex-wrap items-center gap-2">
            <Avatar
              name={member.display_name ?? member.email ?? '?'}
              picture={member.picture}
              size="sm"
              muted={member.pending}
            />
            <span>
              {member.display_name ?? <span className="text-muted">Not logged in yet</span>}
            </span>
            {member.pending && <Badge tone="warn">invited</Badge>}
          </span>
        ),
    },
    {
      header: 'Email',
      width: '34%',
      sortValue: (member) => member.email ?? '',
      cell: (member) =>
        member.service_account ? (
          <span className="text-muted">Service account</span>
        ) : (
          member.email
        ),
    },
    {
      header: 'Role',
      sortValue: (member) => member.role,
      cell: (member) =>
        canManage && !member.service_account ? (
          <Select
            aria-label={`Role of ${member.display_name ?? member.email}`}
            value={member.role}
            disabled={changeRole.isPending}
            onValueChange={(nextRole) =>
              changeRole.mutate({ userId: member.user_id, role: nextRole })
            }
            options={ROLES}
          />
        ) : (
          ROLES.find((role) => role.value === member.role)?.label
        ),
    },
    ...(canManage
      ? [
          {
            header: 'Actions',
            // A service account stays until it is deleted, on its own page.
            cell: (member: Member) =>
              !member.service_account && (
                <Button
                  type="button"
                  variant="quiet"
                  size="sm"
                  disabled={remove.isPending}
                  onClick={() => onRemove(member)}
                >
                  {member.user_id === me.user_id ? 'Leave' : 'Remove'}
                </Button>
              ),
          },
        ]
      : []),
  ]

  return (
    <>
      <ListPage
        breadcrumb={[projectCrumb, { label: 'Members' }]}
        title="Members"
        action={
          canManage && (
            <Button type="button" onClick={() => setAdding(true)}>
              <Icon name="plus" />
              Add member
            </Button>
          )
        }
        banner={
          (addedLabel || changeRole.error || remove.error) && (
            <div className="flex flex-col gap-2">
              {addedLabel && (
                <Banner
                  tone="ok"
                  role="status"
                  className="mb-0"
                  onDismiss={() => setAddedLabel(null)}
                >
                  Added <strong>{addedLabel}</strong> to this project.
                </Banner>
              )}
              <ErrorMessage error={changeRole.error ?? remove.error} />
            </div>
          )
        }
        noun={['member', 'members']}
        rows={members}
        columns={columns}
        rowKey={(member) => member.user_id}
        filterText={(member) =>
          [member.service_account?.name, member.display_name, member.email, member.role]
            .filter(Boolean)
            .join(' ')
        }
        filterPlaceholder="Filter by name, email or role"
        initialSort={{ column: 0, direction: 'ascending' }}
        empty={
          <EmptyState
            title="No members"
            action={
              canManage && (
                <Button type="button" variant="quiet" onClick={() => setAdding(true)}>
                  <Icon name="plus" />
                  Add member
                </Button>
              )
            }
          >
            Owners manage the project; members work with its data.
          </EmptyState>
        }
      />
      {canManage && (
        <AddMemberDialog
          project={project}
          open={adding}
          onOpenChange={setAdding}
          onAdded={setAddedLabel}
        />
      )}
    </>
  )
}

function AddMemberDialog({
  project,
  open,
  onOpenChange,
  onAdded,
}: {
  project: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onAdded: (label: string) => void
}) {
  const add = useAddMember(project)
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<ProjectRole>('member')

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setEmail('')
      setRole('member')
      add.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Add member"
        description="Someone who is not registered yet is registered now: this is how to invite them."
      >
        <DialogForm
          submit="Add member"
          pending="Adding…"
          error={add.error}
          isPending={add.isPending}
          onSubmit={() =>
            add.mutate(
              { email, role },
              {
                onSuccess: () => {
                  handleOpenChange(false)
                  onAdded(email)
                },
              },
            )
          }
        >
          <Field
            label="Email"
            hint="They get in at their first login, once the identity provider has verified it."
          >
            <Input
              required
              type="email"
              autoComplete="off"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </Field>
          <Field label="Role">
            <Select value={role} onValueChange={setRole} options={ROLES} />
          </Field>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}
