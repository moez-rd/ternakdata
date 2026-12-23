import { useSuspenseQuery, type QueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import type { Job } from '@/api/client'
import { catalogsQuery } from '@/features/catalogs/api'
import { ingestionsQuery } from '@/features/ingestions/api'
import { jobsQuery } from '@/features/jobs/api'
import {
  changesOf,
  codeOfSearch,
  hasProblems,
  isCodeMoved,
  isRepositoryMoved,
  newCode,
  newEachRun,
  newSchedule,
  problemsOf,
  requestOf,
  valuesOf,
  type CodeValues,
  type EachRun,
  type JobFormValues,
  type JobProblems,
  type NewJobSearch,
} from '@/features/jobs/jobForm'
import { useJobTargets } from '@/features/jobs/useJobTargets'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import { transformationsQuery } from '@/features/transformations/api'
import { folderQuery, workspacesQuery } from '@/features/workspaces/api'
import { parentOf, sharedWorkspaceId } from '@/features/workspaces/workspacePaths'

/** What a route loads before it shows the form. */
export function loadJobForm(queryClient: QueryClient, project: string) {
  return Promise.all([
    queryClient.ensureQueryData(ingestionsQuery(project)),
    queryClient.ensureQueryData(transformationsQuery(project)),
    queryClient.ensureQueryData(jobsQuery(project)),
    queryClient.ensureQueryData(workspacesQuery(project)),
    queryClient.ensureQueryData(serviceAccountsQuery(project)),
    queryClient.ensureQueryData(catalogsQuery(project)),
  ])
}

/** The code that the form for a new job starts with, from the page's address. */
export async function loadStartCode(
  queryClient: QueryClient,
  project: string,
  search: NewJobSearch,
): Promise<CodeValues> {
  const { workspace, file } = search
  const workspaces = await queryClient.ensureQueryData(workspacesQuery(project))
  // Nothing is filled in when the folder cannot be read, as when it is not there.
  const folder =
    workspace && file
      ? await queryClient
          .fetchQuery({ ...folderQuery({ project, id: workspace }, parentOf(file)), staleTime: 0 })
          .catch(() => null)
      : null
  return codeOfSearch(
    search,
    workspaces,
    (folder?.entries ?? []).map(({ path }) => path),
  )
}

const NO_PROBLEMS: JobProblems = { parameters: [] }

/**
 * The state of the form that creates a job, or changes `job`: its values, what they may be, what
 * is wrong with them once `check` was asked, and the request they make. The cards in
 * JobSections.tsx show it. `startCode` is the code a new job starts with.
 */
export function useJobForm(project: string, job: Job | null, startCode?: CodeValues) {
  // As the form opened with it: what differs is told from that.
  const [saved] = useState(job)
  const { ingestions, transformations, upstreams } = useJobTargets(project, saved?.id)
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const { data: accounts } = useSuspenseQuery(serviceAccountsQuery(project))
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const [checked, setChecked] = useState(false)
  const [values, setValues] = useState<JobFormValues>(() =>
    saved
      ? valuesOf(
          saved,
          transformations.find(({ id }) => id === saved.target.id),
        )
      : {
          displayName: '',
          runs: 'script',
          code: startCode ?? newCode(sharedWorkspaceId(workspaces)),
          parameters: [],
          runAs: '',
          catalog: '',
          namespace: '',
          ingestion: ingestions[0]?.id ?? '',
          transformation: transformations[0]?.id ?? '',
          each: newEachRun(transformations[0]),
          triggers: [newSchedule()],
          retries: 0,
          retryDelay: 60,
        },
  )
  const transformation = transformations.find(({ id }) => id === values.transformation)
  const problems = problemsOf(values)

  function change(changed: Partial<JobFormValues>) {
    setValues((current) => ({ ...current, ...changed }))
  }

  return {
    project,
    /** The job it changes; null while it creates one. */
    saved,
    values,
    change,
    changeCode: (changed: Partial<CodeValues>) => change({ code: { ...values.code, ...changed } }),
    changeEach: (changed: Partial<EachRun>) => change({ each: { ...values.each, ...changed } }),
    /** Runs another kind of thing, all of it. */
    changeRuns: (runs: JobFormValues['runs']) =>
      change({ runs, each: newEachRun(transformation) }),
    /** Runs another ingestion or transformation, all of it. */
    changeTarget: (kind: 'ingestion' | 'transformation', id: string) =>
      change({ [kind]: id, each: newEachRun(transformations.find((t) => t.id === id)) }),
    ingestions,
    transformations,
    upstreams,
    ingestion: ingestions.find(({ id }) => id === values.ingestion),
    transformation,
    /** The service account it runs as, once picked. */
    runAs: accounts.find(({ id }) => id === values.runAs),
    catalogs: catalogs.filter(
      ({ status, sql_name }) => status === 'active' || sql_name === values.catalog,
    ),
    problems: checked ? problems : NO_PROBLEMS,
    /** Shows what is wrong from now on; whether nothing is. */
    check() {
      setChecked(true)
      return !hasProblems(problems)
    },
    request: requestOf(values, transformation?.kind),
    /** What differs from the saved job. */
    changes: saved ? changesOf(saved, values, transformation) : {},
    isCodeMoved: saved !== null && isCodeMoved(saved, values),
    isRepositoryMoved: saved !== null && isRepositoryMoved(saved, values),
  }
}

export type JobForm = ReturnType<typeof useJobForm>
