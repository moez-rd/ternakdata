import { Link } from '@tanstack/react-router'
import type { Endpoint } from '@/api/client'

/** The collections that hold an endpoint, each a link to it. */
export function CollectionLinks({
  project,
  collections,
}: {
  project: string
  collections: Endpoint['collections']
}) {
  return collections.map((collection, index) => (
    <span key={collection.id}>
      {index > 0 && ', '}
      <Link
        to="/p/$project/sharing/collections/$collection"
        params={{ project, collection: collection.id }}
      >
        {collection.display_name}
      </Link>
    </span>
  ))
}
