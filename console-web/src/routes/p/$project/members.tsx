import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { Member, ProjectRole } from '../../../api/client'
import { meQuery } from '../../../api/me'
import {
  membersQuery,
  useAddMember,
  useCanManageProject,
  useChangeRole,
  useRemoveMember,
} from '../../../api/members'
import { ErrorMessage } from '../../../components/ErrorMessage'
import { PageHeader } from '../../../components/PageHeader'
import { useWhoFields } from '../../../components/WhoFields'

export const Route = createFileRoute('/p/$project/members')({
  component: MembersPage,
})

const ROLES: { value: ProjectRole; label: string }[] = [
  { value: 'owner', label: 'Owner' },
  { value: 'member', label: 'Member' },
]

function MembersPage() {
  const { project } = Route.useParams()
  const { data: members } = useSuspenseQuery(membersQuery(project))
  const { data: me } = useSuspenseQuery(meQuery())
  const canManage = useCanManageProject(project)
  const navigate = useNavigate()
  const changeRole = useChangeRole(project)
  const remove = useRemoveMember(project)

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

  return (
    <>
      <PageHeader title="Members" />
      <p className="muted">
        Owners manage the project: its members, catalogs and settings. Members work with the
        data in every catalog.
      </p>
      {members.length === 0 ? (
        <p className="muted">No members yet.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Email or subject</th>
              <th>Role</th>
              {canManage && <th aria-label="Actions" />}
            </tr>
          </thead>
          <tbody>
            {members.map((member) => (
              <tr key={member.user_id}>
                <td>
                  {member.display_name ?? <span className="muted">Not logged in yet</span>}{' '}
                  {member.pending && <span className="badge badge-provisioning">invited</span>}
                </td>
                <td>{member.email ?? <code>{member.subject}</code>}</td>
                <td>
                  {canManage ? (
                    <select
                      aria-label="Role"
                      value={member.role}
                      disabled={changeRole.isPending}
                      onChange={(event) =>
                        changeRole.mutate({
                          userId: member.user_id,
                          role: event.target.value as ProjectRole,
                        })
                      }
                    >
                      {ROLES.map((role) => (
                        <option key={role.value} value={role.value}>
                          {role.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    ROLES.find((role) => role.value === member.role)?.label
                  )}
                </td>
                {canManage && (
                  <td>
                    <button
                      type="button"
                      className="button-quiet"
                      disabled={remove.isPending}
                      onClick={() => onRemove(member)}
                    >
                      {member.user_id === me.user_id ? 'Leave' : 'Remove'}
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ErrorMessage error={changeRole.error ?? remove.error} />
      {canManage && <AddMemberForm project={project} />}
    </>
  )
}

function AddMemberForm({ project }: { project: string }) {
  const add = useAddMember(project)
  const { who, fields, reset } = useWhoFields()
  const [role, setRole] = useState<ProjectRole>('member')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    add.mutate({ ...who, role }, { onSuccess: reset })
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>Add a member</h2>
      <p className="muted">
        Someone who is not registered yet is registered now: this is how to invite them.
      </p>
      {fields}
      <label>
        Role
        <select value={role} onChange={(event) => setRole(event.target.value as ProjectRole)}>
          {ROLES.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </label>
      <ErrorMessage error={add.error} />
      <button type="submit" disabled={add.isPending}>
        {add.isPending ? 'Adding…' : 'Add member'}
      </button>
    </form>
  )
}
