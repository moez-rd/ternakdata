import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import type { Run } from '@/api/client'

/** A target's name, or `children`, as a link to its page. A script's is the page of its job,
 * which has its id. */
export function TargetLink({
  project,
  target: { kind, id, display_name: name },
  children = name,
}: {
  project: string
  target: Run['target']
  children?: ReactNode
}) {
  switch (kind) {
    case 'ingestion':
      return (
        <Link to="/p/$project/ingestions/$ingestion" params={{ project, ingestion: id }}>
          {children}
        </Link>
      )
    case 'transformation':
      return (
        <Link to="/p/$project/transformations/$transformation" params={{ project, transformation: id }}>
          {children}
        </Link>
      )
    case 'script':
      return (
        <Link to="/p/$project/jobs/$job" params={{ project, job: id }}>
          {children}
        </Link>
      )
  }
}
