import type { MissingGrant, RunAs } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Checkbox'
import { useGiveMissing } from '@/features/grants/api'
import { missingLines, type MissingLine } from '@/features/grants/missing'
import type { GrantOffer } from '@/features/grants/useGrantOffer'
import { useCanManageProject } from '@/features/projects/api'

/** Warns that the account a target or query endpoint runs as lacks grants, with a button for
 * owners to give each. */
export function MissingGrants({
  project,
  account,
  missing,
  fails,
}: {
  project: string
  account: RunAs
  missing: readonly MissingGrant[]
  /** What fails without them. */
  fails: 'Runs' | 'Calls'
}) {
  const isOwner = useCanManageProject(project)
  const lines = missingLines(missing, isOwner)
  if (lines.length === 0) {
    return null
  }
  return (
    <Banner
      tone="warn"
      role="status"
      className="mb-0"
      title={`Service account ${account.name} lacks access`}
    >
      <p className="m-0">
        {fails} fail until it has{lines.length === 1 ? ' this grant' : ' these grants'}.
        {!isOwner && ' Ask an owner of the project to give access.'}
      </p>
      <ul className="m-0 mt-2 flex list-none flex-col gap-2 p-0">
        {lines.map((line) => (
          <Line key={line.text} project={project} account={account.id} line={line} />
        ))}
      </ul>
    </Banner>
  )
}

function Line({
  project,
  account,
  line: { text, give },
}: {
  project: string
  account: string
  line: MissingLine
}) {
  const giving = useGiveMissing(project)
  return (
    <li className="flex flex-col gap-2">
      <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="wrap-anywhere first-letter:uppercase">{text}</span>
        {give && (
          <Button
            type="button"
            variant="quiet"
            size="sm"
            aria-label={`Give ${text}`}
            disabled={giving.isPending}
            onClick={() => giving.mutate({ account, grant: give })}
          >
            {giving.isPending ? 'Giving…' : 'Give access'}
          </Button>
        )}
      </span>
      <ErrorMessage error={giving.error} />
    </li>
  )
}

/** In a target's form: the offer to give its account the write access it lacks. */
export function GrantOfferField({
  offer,
  account,
}: {
  offer: GrantOffer
  /** The account's name. */
  account: string | undefined
}) {
  if (!offer.text || !account) {
    return null
  }
  return (
    <div className="flex flex-col gap-1">
      <Checkbox checked={offer.on} onCheckedChange={offer.setOn}>
        <span className="wrap-anywhere">
          Give {account} {offer.text}
        </span>
      </Checkbox>
      <p className="m-0 text-sm text-muted">
        {offer.on
          ? 'It has no write access there yet. It gets it when you save.'
          : 'It has no write access there: runs fail until an owner gives it.'}
      </p>
    </div>
  )
}
