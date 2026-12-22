import { useState } from 'react'
import type { SampleRequest } from '@/api/client'
import { useSampleItem } from '@/features/connections/api'
import { Button } from '@/components/ui/Button'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Fieldset } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import type { SourceFieldsProps } from '@/features/connections/connectors/types'
import { formatBytes, formatDateTime } from '@/lib/format'
import type { Item } from '@/features/connections/items'

/** One file of a sample, as a connector that reads files lists it. */
interface SampleFile {
  path: string
  size: number
  modified_at: string
  etag: string
}

/**
 * Try for a source of files: picks one set of files and lists the first files it copies,
 * read live from the system. For connectors that read files, with the sample capability.
 */
export function FilesTry({ connector, project, connection, source }: SourceFieldsProps) {
  const sample = useSampleItem(project, connection)
  const items = ((source[connector.source_items] ?? []) as Item[]).filter((item) => item.name)
  const [chosen, setChosen] = useState('')
  const item = items.find((it) => it.name === chosen) ?? items[0]
  const files = (sample.data?.rows ?? []) as unknown as SampleFile[]

  return (
    <Fieldset legend="Try">
      <div className="flex items-center gap-4">
        {items.length > 1 && (
          <Select
            aria-label="Set of files"
            value={item?.name ?? ''}
            onValueChange={setChosen}
            options={items.map((it) => ({ value: it.name, label: it.name }))}
          />
        )}
        <Button
          type="button"
          variant="quiet"
          disabled={!item || sample.isPending}
          // Checked by the connection's connector, on the server.
          onClick={() => item && sample.mutate({ item: item as SampleRequest['item'] })}
        >
          {sample.isPending
            ? 'Listing…'
            : item
              ? `List the files of ${item.name}`
              : 'Name a set of files first'}
        </Button>
        <ErrorMessage error={sample.error} />
      </div>
      {sample.data && (
        <>
          <p className="text-muted">
            <code className="wrap-anywhere">{sample.data.url}</code>: {sample.data.row_count} files
            {sample.data.row_count > files.length && `, the first ${files.length} shown`}.
          </p>
          {files.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>Path</th>
                  <th>Size</th>
                  <th>Modified</th>
                  <th>ETag</th>
                </tr>
              </thead>
              <tbody>
                {files.map((file) => (
                  <tr key={file.path}>
                    <td className="wrap-anywhere">
                      <code>{file.path}</code>
                    </td>
                    <td className="tabular-nums">{formatBytes(file.size)}</td>
                    <td>{formatDateTime(file.modified_at)}</td>
                    <td className="wrap-anywhere text-muted">
                      <code>{file.etag}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </Fieldset>
  )
}
