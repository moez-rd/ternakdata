import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import type { Job } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Banner } from '@/components/ui/Banner'
import { Card } from '@/components/ui/Card'
import { Properties, Property } from '@/components/ui/Properties'
import { eachRunText, whatRuns } from '@/features/jobs/jobs'
import { TargetLink } from '@/features/runs/TargetLink'
import { changesQuery } from '@/features/versions/api'
import { canPublish, publisherOf } from '@/features/versions/permissions'
import { describeChanges, mainFilePath } from '@/features/versions/publishedTarget'
import { useWorkspaceName } from '@/features/workspaces/api'
import { workspaceFileLink } from '@/features/workspaces/workspacePaths'
import { buttonStyles } from '@/lib/styles'

type Script = NonNullable<Job['script']>
type Code<Kind extends Script['code']['kind']> = Extract<Script['code'], { kind: Kind }>

/** What a job runs: its Python file or notebook and where that is, or the ingestion or
 * transformation and what each run does. */
export function JobWhat({ project, job }: { project: string; job: Job }) {
  const { script } = job
  if (!script) {
    return (
      <WhatCard job={job} title={<TargetLink project={project} target={job.target} />}>
        <Properties>
          <Property label="Each run">{eachRunText(job)}</Property>
        </Properties>
      </WhatCard>
    )
  }
  const { code } = script
  if (code.kind === 'git') {
    return (
      <WhatCard job={job}>
        <GitCode code={code} hasToken={script.has_code_secret} />
      </WhatCard>
    )
  }
  return (
    <WhatCard
      job={job}
      action={
        <Link
          {...workspaceFileLink(project, code.workspace_id, mainFilePath(code.folder, code.main))}
          className={buttonStyles('quiet')}
        >
          <Icon name="rename" />
          Open in workspace
        </Link>
      }
    >
      <WorkspaceCode project={project} code={code} version={script.published_version} />
      <UnpublishedChanges project={project} job={job.id} script={script} />
    </WhatCard>
  )
}

function WhatCard({
  job,
  title,
  action,
  children,
}: {
  job: Job
  /** In place of the name of what it runs. */
  title?: ReactNode
  action?: ReactNode
  children: ReactNode
}) {
  const { icon, kind, name } = whatRuns(job)
  return (
    <Card className="mt-0 flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Icon name={icon} size={32} className="text-accent" />
        <div className="min-w-0 flex-1 basis-48">
          <h2 className="m-0 wrap-anywhere">{title ?? name}</h2>
          <span className="text-sm text-muted">{kind}</span>
        </div>
        {action}
      </div>
      {children}
    </Card>
  )
}

function WorkspaceCode({
  project,
  code: { workspace_id, folder, main },
  version,
}: {
  project: string
  code: Code<'workspace'>
  version: number | null
}) {
  const workspace = useWorkspaceName({ project, id: workspace_id })
  return (
    <Properties columns={3}>
      <Property label="Workspace">{workspace}</Property>
      <Property label="Folder">{folder ? `${folder}/` : 'The whole workspace'}</Property>
      {main.includes('/') && <Property label="File">{main}</Property>}
      <Property label="Runs use">{version === null ? 'Nothing yet' : `Version ${version}`}</Property>
    </Properties>
  )
}

function GitCode({ code: { url, ref, main }, hasToken }: { code: Code<'git'>; hasToken: boolean }) {
  return (
    <Properties columns={3}>
      <Property label="Repository">{url}</Property>
      <Property label="Branch or tag" note="Each run takes its latest commit">
        {ref}
      </Property>
      {main.includes('/') && <Property label="File">{main}</Property>}
      {hasToken && <Property label="Access token">Saved</Property>}
    </Properties>
  )
}

/** Says that the workspace has other code than the version that runs use, and who can publish it. */
function UnpublishedChanges({
  project,
  job,
  script,
}: {
  project: string
  job: string
  script: Script
}) {
  const { data: changes, error } = useQuery(changesQuery({ project, family: 'jobs', id: job }))
  const what = changes && describeChanges(changes)
  if (!what) {
    return <ErrorMessage error={error} />
  }
  const runs = `Runs keep running version ${changes.version}`
  return (
    <Banner tone="info" role="status" className="mb-0">
      <strong>{what}.</strong>{' '}
      {canPublish('jobs', script, false)
        ? `${runs} until you publish.`
        : `${runs}. Ask ${publisherOf('jobs', script)} to publish.`}
    </Banner>
  )
}
