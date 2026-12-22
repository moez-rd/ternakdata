import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { EmptyState } from '@/components/ui/EmptyState'
import { isActive, runOutputQuery, runOutputUrl, runQuery } from '@/features/runs/api'
import { hiddenDetails } from '@/features/runs/details'
import { DetailsHidden } from '@/features/runs/DetailsHidden'
import { NotebookView } from '@/features/runs/NotebookView'
import { buttonStyles } from '@/lib/styles'

// The run's Output tab: the notebook as the run executed it, up to the cell that failed.
export const Route = createFileRoute('/p/$project/runs/$run/output')({
  component: OutputTab,
})

function OutputTab() {
  const { project, run: runId } = Route.useParams()
  const { data: run } = useSuspenseQuery(runQuery(project, runId))
  const hidden = hiddenDetails(run)
  const output = useQuery({ ...runOutputQuery(project, run), enabled: !isActive(run) && !hidden })

  let body
  if (hidden) {
    body = <DetailsHidden reason={hidden} />
  } else if (isActive(run)) {
    body = (
      <EmptyState title="The run goes on">
        The executed notebook shows here once the run ends. The Log tab shows what its cells print
        meanwhile.
      </EmptyState>
    )
  } else if (output.isPending) {
    body = <p className="m-0 text-muted">Loading…</p>
  } else if (output.data === null) {
    body = (
      <EmptyState title="No output">
        The run kept no executed notebook: it stopped before its cells ran, or was cancelled.
      </EmptyState>
    )
  } else if (output.data) {
    body = (
      <>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <span className="text-sm text-muted">
            The notebook as this run executed it. What its code shows in HTML runs apart from the
            console.
          </span>
          <a href={runOutputUrl(project, run.id)} className={buttonStyles('quiet', undefined, { size: 'sm' })}>
            <Icon name="download" />
            Download notebook
          </a>
        </div>
        <NotebookView notebook={output.data} />
      </>
    )
  }

  return (
    <div className="px-8 pt-6 pb-8 max-md:px-4">
      <ErrorMessage error={output.error} />
      {body}
    </div>
  )
}
