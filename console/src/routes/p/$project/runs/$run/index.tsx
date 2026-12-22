import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { Banner } from '@/components/ui/Banner'
import { runQuery } from '@/features/runs/api'
import { hiddenDetails } from '@/features/runs/details'
import { DetailsHidden } from '@/features/runs/DetailsHidden'
import { RunLog } from '@/features/runs/RunLog'

// The run's Log tab: why it failed, if it did, then what the runner wrote.
export const Route = createFileRoute('/p/$project/runs/$run/')({
  component: LogTab,
})

function LogTab() {
  const { project, run: runId } = Route.useParams()
  const { data: run } = useSuspenseQuery(runQuery(project, runId))
  const hidden = hiddenDetails(run)

  return (
    <div className="px-8 pt-6 max-md:px-4">
      {run.error && (
        <Banner tone="fail" title="The run failed">
          <p className="m-0 whitespace-pre-wrap wrap-anywhere">{run.error}</p>
        </Banner>
      )}
      {hidden ? <DetailsHidden reason={hidden} /> : <RunLog project={project} run={run} page />}
    </div>
  )
}
