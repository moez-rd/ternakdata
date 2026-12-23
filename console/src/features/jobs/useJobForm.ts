import { useSuspenseQuery, type QueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { catalogsQuery } from '@/features/catalogs/api'
import { ingestionsQuery } from '@/features/ingestions/api'
import { jobsQuery } from '@/features/jobs/api'
import {
  hasProblems,
  newEachRun,
  newSchedule,
  problemsOf,
  requestOf,
  type CodeValues,
  type EachRun,
  type JobFormValues,
  type JobProblems,
} from '@/features/jobs/jobForm'
import { useJobTargets } from '@/features/jobs/useJobTargets'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import { transformationsQuery } from '@/features/transformations/api'
import { workspacesQuery } from '@/features/workspaces/api'
import { sharedWorkspaceId } from '@/features/workspaces/workspacePaths'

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

const NO_PROBLEMS: JobProblems = { parameters: [] }

/**
 * The state of the form that creates a job: its values, what they may be, what is wrong with
 * them once `check` was asked, and the request they make. The cards in JobSections.tsx show it.
 */
export function useJobForm(project: string) {
  const { ingestions, transformations, upstreams } = useJobTargets(project)
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const { data: accounts } = useSuspenseQuery(serviceAccountsQuery(project))
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const [checked, setChecked] = useState(false)
  const [values, setValues] = useState<JobFormValues>(() => ({
    displayName: '',
    runs: 'script',
    code: {
      from: 'workspace',
      workspace: sharedWorkspaceId(workspaces),
      file: '',
      whole: false,
      url: '',
      ref: 'main',
      gitFile: '',
      token: '',
    },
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
  }))
  const transformation = transformations.find(({ id }) => id === values.transformation)
  const problems = problemsOf(values)

  function change(changed: Partial<JobFormValues>) {
    setValues((current) => ({ ...current, ...changed }))
  }

  return {
    project,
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
    catalogs: catalogs.filter(({ status }) => status === 'active'),
    problems: checked ? problems : NO_PROBLEMS,
    /** Shows what is wrong from now on; whether nothing is. */
    check() {
      setChecked(true)
      return !hasProblems(problems)
    },
    request: requestOf(values, transformation?.kind),
  }
}

export type JobForm = ReturnType<typeof useJobForm>
