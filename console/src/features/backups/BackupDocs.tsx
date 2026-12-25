import type { ReactNode } from 'react'

/** A link into the backup guide. `to`: a heading of it, such as "#damage". */
export function BackupDocs({ to = '', children }: { to?: string; children: ReactNode }) {
  return (
    <a href={`https://moez-rd.github.io/ternakdata/backup${to}`} target="_blank" rel="noreferrer">
      {children}
    </a>
  )
}
