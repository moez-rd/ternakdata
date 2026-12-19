import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { Run, Transformation } from '@/api/client'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@/components/ui/Menu'
import { useCanManageProject } from '@/features/projects/api'
import { runName } from '@/features/runs/runs'
import { transformationsQuery, useStartTransformationRun } from '@/features/transformations/api'
import { PublishDialog } from '@/features/transformations/PublishDialog'
import { toast } from '@/lib/toast'

/**
 * Run and Publish in the workspace editor, for a shared file that is the main file of
 * transformations: Run runs the version published last, never the open file. With more
 * than one such transformation, a menu names each.
 */
export function TransformationEditorActions({ project, path }: { project: string; path: string }) {
  const { data: transformations } = useQuery(transformationsQuery(project))
  const canManage = useCanManageProject(project)
  const [publishing, setPublishing] = useState<Transformation | null>(null)
  const matches = (transformations ?? []).filter((t) => mainFile(t) === path)

  if (matches.length === 0) {
    return null
  }
  return (
    <>
      {matches.length === 1 ? (
        <>
          {canManage && (
            <Button type="button" size="sm" variant="quiet" onClick={() => setPublishing(matches[0])}>
              <Icon name="upload" />
              Publish
            </Button>
          )}
          <RunButton project={project} transformation={matches[0]} />
        </>
      ) : (
        <Menu>
          <MenuTrigger render={<Button type="button" size="sm" variant="quiet" />}>
            <Icon name="transformations" />
            {matches.length} transformations
          </MenuTrigger>
          <MenuContent align="end" className="min-w-56">
            {matches.map((transformation) => (
              <RunItem key={transformation.slug} project={project} transformation={transformation} />
            ))}
            {canManage &&
              matches.map((transformation) => (
                <MenuItem key={`publish-${transformation.slug}`} onClick={() => setPublishing(transformation)}>
                  <Icon name="upload" />
                  Publish {transformation.display_name}
                </MenuItem>
              ))}
          </MenuContent>
        </Menu>
      )}
      {publishing && (
        <PublishDialog
          project={project}
          slug={publishing.slug}
          label={publishing.display_name}
          open
          onOpenChange={(open) => !open && setPublishing(null)}
        />
      )}
    </>
  )
}

/** The workspace path of a transformation's main file, for code from a workspace. */
function mainFile(transformation: Transformation): string | null {
  const code = transformation.code
  if (code.kind !== 'workspace') {
    return null
  }
  return code.folder ? `${code.folder}/${code.main}` : code.main
}

function useRun(project: string, transformation: Transformation) {
  const start = useStartTransformationRun(project, transformation.slug)
  const unpublished = transformation.published_version === null
  return {
    disabled: start.isPending || unpublished,
    title: unpublished
      ? `${transformation.display_name} has no published version: publish it first`
      : `Run version ${transformation.published_version} of ${transformation.display_name}`,
    run: () =>
      start.mutate(undefined, {
        onSuccess: (run) => toast.add({ title: <Started project={project} run={run} transformation={transformation} /> }),
        onError: (error) =>
          toast.add({ type: 'error', title: `${transformation.display_name} did not start`, description: error.message }),
      }),
  }
}

function RunButton({ project, transformation }: { project: string; transformation: Transformation }) {
  const { disabled, title, run } = useRun(project, transformation)
  return (
    <Button type="button" size="sm" variant="quiet" disabled={disabled} title={title} onClick={run}>
      <Icon name="play" />
      Run
    </Button>
  )
}

function RunItem({ project, transformation }: { project: string; transformation: Transformation }) {
  const { disabled, title, run } = useRun(project, transformation)
  return (
    <MenuItem disabled={disabled} title={title} onClick={run}>
      <Icon name="play" />
      Run {transformation.display_name}
    </MenuItem>
  )
}

function Started({
  project,
  run,
  transformation,
}: {
  project: string
  run: Run
  transformation: Transformation
}) {
  return (
    <>
      Started{' '}
      <Link to="/p/$project/runs/$run" params={{ project, run: run.id }}>
        run {runName(run)}
      </Link>{' '}
      of {transformation.display_name}, version {run.code_version ?? transformation.published_version}.
    </>
  )
}
