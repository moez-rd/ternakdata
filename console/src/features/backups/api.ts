import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap, type CheckReads } from '@/api/client'
import { meQuery } from '@/api/me'
import { pollInterval, warningsOf } from '@/features/backups/backups'
import { useDismissedOff } from '@/features/backups/dismissedOff'

/** How backups go, and the latest 100. Platform admins only. */
export const backupsQuery = () =>
  queryOptions({
    queryKey: ['backups'],
    queryFn: () => unwrap(api.GET('/api/v1/backups')),
    refetchInterval: (query) => pollInterval(query.state.data),
  })

/** The backups and what to warn about; nothing, and no request, for who is not a platform admin. */
export function useBackupWarnings() {
  const { data: me } = useQuery(meQuery())
  const { data } = useQuery({ ...backupsQuery(), enabled: me?.is_platform_admin ?? false })
  const dismissed = useDismissedOff()
  const backups = me?.is_platform_admin ? data : undefined
  return { backups, warnings: backups ? warningsOf(backups, dismissed) : [] }
}

function useAsk<T>(ask: (what: T) => Promise<unknown>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ask,
    // Also after a refusal: something runs, or stopped, that the page does not show yet.
    onSettled: () => queryClient.invalidateQueries({ queryKey: backupsQuery().queryKey }),
  })
}

/** Asks the backup service for a backup. */
export const useAskForBackup = () => useAsk<void>(() => unwrap(api.POST('/api/v1/backups')))

/** Asks the backup service for a check. */
export const useAskForCheck = () =>
  useAsk((reads: CheckReads) => unwrap(api.POST('/api/v1/backups/checks', { body: { reads } })))
