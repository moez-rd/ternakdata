import { useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import type { Token } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { tokensQuery, useRevokeToken } from '@/features/service-accounts/api'
import { formatDateTime } from '@/lib/format'

/** A service account's tokens, for the project's owners. */
export function Tokens({ project, account }: { project: string; account: string }) {
  const { data: tokens } = useSuspenseQuery(tokensQuery(project, account))
  const revoke = useRevokeToken(project, account)
  // When the page opened: whether a token has expired since does not need to be live.
  const [now] = useState(Date.now)

  return (
    <section className="flex flex-col gap-3">
      <h2 className="m-0">Tokens</h2>
      <p className="m-0 text-muted">
        A token acts as this service account, with all it may reach. Give each app or job its own,
        so you can revoke one without the others.
      </p>
      <ErrorMessage error={revoke.error} />
      {tokens.length === 0 ? (
        <EmptyState title="No tokens yet">
          Create a token to call the API or MCP server as this service account.
        </EmptyState>
      ) : (
        <Table className="min-w-[44rem]">
          <TableHead>
            <TableRow>
              <TableColumnHeader>Name</TableColumnHeader>
              <TableColumnHeader>Starts with</TableColumnHeader>
              <TableColumnHeader>Created</TableColumnHeader>
              <TableColumnHeader>Expires</TableColumnHeader>
              <TableColumnHeader>Last used</TableColumnHeader>
              <TableColumnHeader>Actions</TableColumnHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {tokens.map((token) => (
              <TableRow key={token.id}>
                <TableRowHeader>{token.name}</TableRowHeader>
                <TableCell>
                  <code>{token.prefix}…</code>
                </TableCell>
                <TableCell className="whitespace-nowrap tabular-nums">
                  {formatDateTime(token.created_at)}
                </TableCell>
                <TableCell className="whitespace-nowrap tabular-nums">
                  {token.expires_at ? formatDateTime(token.expires_at) : 'Never'}
                </TableCell>
                <TableCell className="whitespace-nowrap tabular-nums">
                  {token.last_used_at ? (
                    formatDateTime(token.last_used_at)
                  ) : (
                    <span className="text-muted">-</span>
                  )}
                </TableCell>
                <TableCell>
                  <TokenState
                    token={token}
                    now={now}
                    revoking={revoke.isPending}
                    onRevoke={() => revoke.mutate(token.id)}
                  />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  )
}

function TokenState({
  token,
  now,
  revoking,
  onRevoke,
}: {
  token: Token
  now: number
  revoking: boolean
  onRevoke: () => void
}) {
  if (token.revoked_at) {
    return <Badge>revoked</Badge>
  }
  if (token.expires_at && Date.parse(token.expires_at) <= now) {
    return <Badge>expired</Badge>
  }
  return (
    <Button type="button" variant="quiet" size="sm" disabled={revoking} onClick={onRevoke}>
      Revoke
    </Button>
  )
}

/** The token just created. Shown only now: Ternakdata keeps only its hash. */
export function NewTokenBanner({ token, onDismiss }: { token: string; onDismiss: () => void }) {
  const [copied, setCopied] = useState(false)
  const curl = `curl -H "Authorization: Bearer ${token}" '${window.location.origin}/api/v1/me'`

  function copy() {
    void navigator.clipboard.writeText(token).then(() => setCopied(true))
  }

  return (
    <Banner tone="warn" role="status" className="mb-0" onDismiss={onDismiss}>
      <p className="mt-0 mb-2">
        <strong>Copy the token now.</strong> It is not shown again: if it is lost, create another
        and revoke this one.
      </p>
      <div className="mb-2 flex flex-wrap items-center gap-3">
        <code className="wrap-anywhere">{token}</code>
        <Button type="button" size="sm" onClick={copy}>
          <Icon name={copied ? 'check' : 'copy'} />
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
      <p className="mt-0 mb-1.5 text-muted">Try it: this answers with who the token acts as.</p>
      <pre className="m-0 max-h-[50vh] overflow-auto rounded-md border border-border bg-bg p-3 text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere">
        {curl}
      </pre>
    </Banner>
  )
}
