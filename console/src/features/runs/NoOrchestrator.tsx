import { useQuery } from '@tanstack/react-query'
import { orchestratorsQuery } from '@/features/runs/api'
import { Banner } from '@/components/ui/Banner'

/** Warns, when `when` holds (a run or packages wait, or a job has triggers), that no orchestrator is
 * running: nothing runs until one starts. */
export function NoOrchestrator({ when, className }: { when: boolean; className?: string }) {
  const orchestrators = useQuery({ ...orchestratorsQuery(), enabled: when })
  if (!when || orchestrators.data?.length !== 0) return null
  return (
    <Banner tone="warn" role="status" className={className}>
      No orchestrator is running: queued runs and package installs wait, and jobs do not fire, until one starts.
    </Banner>
  )
}
