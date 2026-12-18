import { createFileRoute } from '@tanstack/react-router'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { useWorkspaceActions } from '@/features/workspaces/workspaceActions'

export const Route = createFileRoute('/p/$project/workspace/')({
  component: WorkspaceIndex,
})

function WorkspaceIndex() {
  const actions = useWorkspaceActions()

  return (
    <>
      <h1 className="sr-only">Workspace</h1>
      <EmptyState
        title="No file open"
        className="m-8"
        action={
          <div className="flex flex-wrap gap-2">
            <Button type="button" onClick={() => actions.openNew('new-file')}>
              <Icon name="file-new" />
              New file
            </Button>
            <Button type="button" variant="quiet" onClick={() => actions.openNew('upload')}>
              <Icon name="upload" />
              Upload
            </Button>
          </div>
        }
      >
        Pick a file from <strong>Mine</strong> or <strong>Shared</strong>, or create one.
      </EmptyState>
    </>
  )
}
