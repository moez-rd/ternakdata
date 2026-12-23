import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState } from 'react'
import type { Group } from '@/api/client'
import { Icon } from '@/components/Icon'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { OwnersOnly, WaitingChanges } from '@/features/grants/AccessPage'
import {
  CreateGroupDialog,
  DeleteGroupDialog,
  GroupMembersDialog,
  RenameGroupDialog,
} from '@/features/grants/GroupDialogs'
import { groupsQuery } from '@/features/grants/groupsApi'
import { useAccessHeader } from '@/features/grants/useAccessHeader'
import { memberLabel } from '@/features/service-accounts/candidates'

export const Route = createFileRoute('/p/$project/access/groups')({
  staticData: { template: true },
  component: GroupsPage,
})

const DIALOGS = {
  Members: GroupMembersDialog,
  Rename: RenameGroupDialog,
  Delete: DeleteGroupDialog,
}
type Action = keyof typeof DIALOGS
const ACTIONS = Object.keys(DIALOGS) as Action[]

function GroupsPage() {
  const { project } = Route.useParams()
  return (
    <OwnersOnly project={project}>
      <Groups project={project} />
    </OwnersOnly>
  )
}

function Groups({ project }: { project: string }) {
  const header = useAccessHeader(project)
  const { data: groups } = useSuspenseQuery(groupsQuery(project))
  const [creating, setCreating] = useState(false)
  // What is picked stays while its dialog closes.
  const [picked, setPicked] = useState<{ action: Action; id: string } | null>(null)
  const [open, setOpen] = useState(false)
  const group = groups.find(({ id }) => id === picked?.id)
  const ActionDialog = picked && DIALOGS[picked.action]

  function show(action: Action, { id }: Group) {
    setPicked({ action, id })
    setOpen(true)
  }

  const create = (variant?: 'quiet') => (
    <Button type="button" variant={variant} onClick={() => setCreating(true)}>
      <Icon name="plus" />
      Create group
    </Button>
  )

  const columns: ListColumn<Group>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '20%',
      sortValue: (each) => each.display_name,
      cell: (each) => (
        <span className="inline-flex items-center gap-2 [overflow-wrap:anywhere]">
          <Icon name="members" className="text-muted" />
          {each.display_name}
        </span>
      ),
    },
    {
      header: 'Members',
      width: '30%',
      sortValue: (each) => each.members.length,
      cell: ({ members }) =>
        members.length === 0 ? (
          <span className="text-muted">Nobody yet</span>
        ) : (
          <span className="[overflow-wrap:anywhere]">
            {members.slice(0, 3).map(memberLabel).join(', ')}
            {members.length > 3 && ` and ${members.length - 3} more`}
          </span>
        ),
    },
    {
      header: 'Grants',
      width: '10%',
      sortValue: (each) => each.grants,
      cell: (each) => <span className="tabular-nums">{each.grants}</span>,
    },
    {
      header: 'Actions',
      cell: (each) => (
        <span className="flex gap-2">
          {ACTIONS.map((action) => (
            <Button
              key={action}
              type="button"
              variant="quiet"
              size="sm"
              aria-label={`${action}: ${each.display_name}`}
              onClick={() => show(action, each)}
            >
              {action}
            </Button>
          ))}
        </span>
      ),
    },
  ]

  return (
    <>
      <ListPage
        {...header}
        action={create()}
        banner={
          <div className="flex flex-col gap-3">
            <p className="m-0 text-muted">
              Whoever is in a group has what its grants give, besides their own. Every person of the
              project is also in All people, which is built in.
            </p>
            <WaitingChanges project={project} />
          </div>
        }
        noun={['group', 'groups']}
        rows={groups}
        columns={columns}
        rowKey={(each) => each.id}
        filterText={(each) => [each.display_name, ...each.members.map(memberLabel)].join(' ')}
        filterPlaceholder="Filter by name or member"
        initialSort={{ column: 0, direction: 'ascending' }}
        empty={
          <EmptyState title="No groups yet" action={create('quiet')}>
            A group gives several people and service accounts the same access.
          </EmptyState>
        }
      />
      <CreateGroupDialog
        project={project}
        open={creating}
        onOpenChange={setCreating}
        onCreated={(made) => show('Members', made)}
      />
      {group && ActionDialog && (
        <ActionDialog project={project} group={group} open={open} onOpenChange={setOpen} />
      )}
    </>
  )
}
