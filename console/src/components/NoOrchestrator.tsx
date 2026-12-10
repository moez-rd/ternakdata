import { useQuery } from '@tanstack/react-query'
import { orchestratorsQuery } from '@/api/orchestrators'
import { Notice } from '@/components/ui/Notice'

/** Warns, when `when` holds (a run waits, or a job has triggers), that no orchestrator is
 * running: nothing runs until one starts. */
export function NoOrchestrator({ when }: { when: boolean }) {
  const orchestrators = useQuery({ ...orchestratorsQuery(), enabled: when })
  if (!when || orchestrators.data?.length !== 0) return null
  return (
    <Notice icon="warning" role="status">
      No orchestrator is running: queued runs wait, and jobs do not fire, until one starts.
    </Notice>
  )
}
