import { useSuspenseQuery } from '@tanstack/react-query'
import { Field } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import { workspacesQuery } from '@/features/workspaces/api'

/** Picks the workspace code comes from, by its id: one of the project's shared ones. */
export function SharedWorkspaceField({
  project,
  value,
  onChange,
}: {
  project: string
  value: string
  onChange: (workspace: string) => void
}) {
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  return (
    <Field label="Workspace" hint="Code comes from a shared workspace, never from a private one.">
      <Select
        value={value}
        onValueChange={onChange}
        placeholder="Pick a workspace"
        options={workspaces
          .filter((workspace) => !workspace.private)
          .map(({ id, display_name }) => ({ value: id, label: display_name }))}
      />
    </Field>
  )
}
