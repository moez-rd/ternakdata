import { useSuspenseQuery } from '@tanstack/react-query'
import type { ProtocolKind } from '@/api/client'
import { protocolsQuery } from '@/features/sharing/api'
import { Checkbox } from '@/components/ui/Checkbox'

/** Which protocols a share enables: how its consumers may read it. */
export function ProtocolsField({
  value,
  onChange,
}: {
  value: ProtocolKind[]
  onChange: (protocols: ProtocolKind[]) => void
}) {
  const { data: protocols } = useSuspenseQuery(protocolsQuery)

  return (
    <fieldset>
      <legend>Protocols</legend>
      {protocols.map((protocol) => (
        <div key={protocol.kind}>
          <Checkbox
            checked={value.includes(protocol.kind)}
            onCheckedChange={(checked) =>
              onChange(
                checked ? [...value, protocol.kind] : value.filter((kind) => kind !== protocol.kind),
              )
            }
          >
            {protocol.title}
          </Checkbox>
          <small className="-mt-2 mb-3 block text-muted">{protocol.description}</small>
        </div>
      ))}
    </fieldset>
  )
}
