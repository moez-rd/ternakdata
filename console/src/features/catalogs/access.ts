import type { Catalog } from '@/api/client'

type Writable = Pick<Catalog, 'may_write' | 'writable_namespaces'>

/**
 * Whether the user may write all of `namespace`, by its levels; the empty one is the catalog.
 * They may then create namespaces in it, delete those in it, and create, rename and delete its
 * volumes. Only hides what the API would refuse anyway; the API decides.
 */
export function mayWriteNamespace(catalog: Writable, namespace: readonly string[]): boolean {
  // The API gives names in lowercase: they are compared without case.
  const levels = namespace.map((level) => level.toLowerCase())
  return (
    catalog.may_write ||
    catalog.writable_namespaces.some((writable) =>
      writable.every((level, depth) => level === levels[depth]),
    )
  )
}
