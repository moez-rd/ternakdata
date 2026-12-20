import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { meQuery } from '@/api/me'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@/components/ui/Menu'
import { useWorkspaceExplorer } from '@/features/workspaces/workspaceExplorerContext'
import { fileIcon, mineLabel, newFileLabel } from '@/features/workspaces/workspacePaths'

export const Route = createFileRoute('/p/$project/workspace/')({
  component: WorkspaceIndex,
})

function WorkspaceIndex() {
  const explorer = useWorkspaceExplorer()
  const { data: me } = useQuery(meQuery())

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
                {explorer.fileTypes.map((type) => (
                  <MenuItem
                    key={type.extension}
                    onClick={() => explorer.startNewFile(type.extension)}
                  >
                    <Icon name={fileIcon(type.extension)} />
                    {newFileLabel(type)}
                  </MenuItem>
                ))}
              </MenuContent>
            </Menu>
            <Button type="button" variant="quiet" onClick={() => explorer.openUpload()}>
              <Icon name="upload" />
              Upload
            </Button>
          </div>
        }
      >
        {explorer.hasMine ? (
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
