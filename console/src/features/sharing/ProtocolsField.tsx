import { useSuspenseQuery } from '@tanstack/react-query'
import type { ProtocolKind } from '@/api/client'
import { protocolsQuery } from '@/features/sharing/api'
import { Checkbox } from '@/components/ui/Checkbox'
import { Fieldset } from '@/components/ui/Field'

/** Which protocols a collection enables: how its consumers may call its endpoints. */
export function ProtocolsField({
  value,
  onChange,
}: {
  value: ProtocolKind[]
  onChange: (protocols: ProtocolKind[]) => void
}) {
  const { data: protocols } = useSuspenseQuery(protocolsQuery)

  return (
    <Fieldset legend="Protocols" className="gap-3">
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
          <p className="m-0 text-sm text-muted">{protocol.description}</p>
        </div>
      ))}
    </Fieldset>
  )
}
