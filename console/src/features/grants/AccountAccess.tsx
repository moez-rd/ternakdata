import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { accessSummary } from '@/features/grants/accessSummary'
import { grantsQuery } from '@/features/grants/api'
import { groupsQuery } from '@/features/grants/groupsApi'

const LIST = new Intl.ListFormat('en-GB')

/** Under the run-as account in a form: what it can read and write, or a warning that it has no
 * access. For owners only: others may not see the grants. */
export function AccountAccess({
  project,
  account,
}: {
  project: string
  account: { id: string; name: string }
}) {
  const grants = useQuery(grantsQuery(project))
  const groups = useQuery(groupsQuery(project))
  if (!grants.data || !groups.data) {
    return <ErrorMessage error={grants.error ?? groups.error} />
  }
  const { writes, reads } = accessSummary(account.id, grants.data, groups.data)

  if (writes.length === 0 && reads.length === 0) {
    return (
      <Banner
        tone="warn"
        role="status"
        className="mb-0"
        title={`Service account ${account.name} has no access yet`}
      >
        Code that reads or writes a table fails. Give it access on the{' '}
        {/* In a new tab, so that the form keeps what is filled in. */}
        <Link to="/p/$project/access" params={{ project }} target="_blank">
          Access page
        </Link>
        , which opens in a new tab.
      </Banner>
    )
  }
  return (
    <Banner tone="info" role="status" className="mb-0 wrap-anywhere">
      {writes.length > 0 && <>Reads and writes {LIST.format(writes)}. </>}
      {reads.length > 0 && (
        <>
          {writes.length > 0 ? 'Also reads' : 'Reads'} {LIST.format(reads)}.{' '}
        </>
      )}
      {writes.length === 0 && <>Writes nothing. </>}
    </Banner>
  )
}
