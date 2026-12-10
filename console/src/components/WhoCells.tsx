import { badgeStyles } from '../lib/styles'

/**
 * The first two cells of a member's or consumer's row: a person's name and email, or a
 * service account's name.
 */
export function WhoCells({
  who,
}: {
  who: { email: string | null; name: string | null; display_name: string | null; pending: boolean }
}) {
  if (who.name !== null) {
    return (
      <>
        <td>
          <code>{who.name}</code>
        </td>
        <td className="text-muted">Service account</td>
      </>
    )
  }
  return (
    <>
      <td>
        {who.display_name ?? <span className="text-muted">Not logged in yet</span>}{' '}
        {who.pending && <span className={badgeStyles('warn')}>invited</span>}
      </td>
      <td>{who.email}</td>
    </>
  )
}
