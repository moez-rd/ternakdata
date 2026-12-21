import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import type { Run } from '@/api/client'
import { isQueued } from '@/features/runs/api'
import { versionsQuery } from '@/features/versions/api'
import {
  evaluatePublishedCode,
  type VersionOwner,
} from '@/features/versions/publishedTarget'

/**
 * Shared publish and run state for a target detail route (ingestion or transformation):
 * loads published versions when needed, evaluates environment runnability, tracks the
 * publish dialog and last started run banner, and derives Run/orchestrator flags.
 */
export function usePublishedTarget({
  owner,
  published,
  current,
  runs,
  isStarting,
}: {
  owner: VersionOwner
  published: boolean
  current: number | null
  runs: readonly Run[] | undefined
  isStarting: boolean
}) {
  const versions = useQuery({ ...versionsQuery(owner), enabled: published })
  const code = evaluatePublishedCode({ published, current, versions: versions.data })
  const [publishing, setPublishing] = useState(false)
  const [startedRun, setStartedRun] = useState<Run | null>(null)
  const waiting = runs?.some(isQueued) ?? false
  const latestRun = runs?.[0]

  return {
    code,
    publishing,
    setPublishing,
    startedRun,
    setStartedRun,
    waiting,
    latestRun,
    runDisabled: isStarting || waiting || code.unrunnable,
    needsOrchestrator: waiting || code.needsOrchestrator,
  }
}
