import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { meQuery } from '@/api/me'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@/components/ui/Menu'
import { fileTypesQuery, workspacesQuery } from '@/features/workspaces/api'
import { useWorkspaceActions } from '@/features/workspaces/workspaceActions'
import { fileIcon, mineLabel, newFileLabel } from '@/features/workspaces/workspacePaths'

export const Route = createFileRoute('/p/$project/workspace/')({
  component: WorkspaceIndex,
})

function WorkspaceIndex() {
  const { project } = Route.useParams()
  const actions = useWorkspaceActions()
  const { data: me } = useQuery(meQuery())
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const hasMine = workspaces.some((workspace) => workspace.private)

  return (
    <>
      <h1 className="sr-only">Workspace</h1>
      <EmptyState
        title="No file open"
        className="m-8"
        action={
          <div className="flex flex-wrap gap-2">
            <Menu>
              <MenuTrigger render={<Button type="button" />}>
                <Icon name="file-new" />
                New file
                <Icon name="chevron-down" />
              </MenuTrigger>
              <MenuContent align="start" className="min-w-44" finalFocus={false}>
                {types.map((type) => (
                  <MenuItem
                    key={type.extension}
                    onClick={() => actions.startNewFile(type.extension)}
                  >
                    <Icon name={fileIcon(type.extension)} />
                    {newFileLabel(type)}
                  </MenuItem>
                ))}
              </MenuContent>
            </Menu>
            <Button type="button" variant="quiet" onClick={() => actions.openUpload()}>
              <Icon name="upload" />
              Upload
            </Button>
          </div>
        }
      >
        {hasMine ? (
          <>
            Pick a file from <strong>Shared</strong> or <strong>{mineLabel(me)}</strong>, or create
            one.
          </>
        ) : (
          <>
            Pick a file from <strong>Shared</strong>, or create one.
          </>
        )}
      </EmptyState>
    </>
  )
}
