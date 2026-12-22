import preview from '#.storybook/preview'
import { ConnectorIcon } from '@/components/ConnectorIcon'
import { Icon } from '@/components/Icon'
import { Flow, FlowNode } from './Flow'
import { Properties, Property } from './Properties'

const meta = preview.meta({
  component: Flow,
  args: {
    over: '4 tables',
    from: (
      <FlowNode title="Source" icon={<ConnectorIcon kind="postgres" />}>
        <Properties columns={3}>
          <Property label="Connection">Shop DB</Property>
          <Property label="Type">PostgreSQL</Property>
          <Property label="Schema">public</Property>
        </Properties>
      </FlowNode>
    ),
    to: (
      <FlowNode
        title="Destination"
        icon={<Icon name="database" size={32} className="text-accent" />}
      >
        <Properties columns={3}>
          <Property label="Catalog">Raw</Property>
          <Property label="Namespace">shop</Property>
        </Properties>
      </FlowNode>
    ),
  },
})

export const Default = meta.story()
