import preview from '#.storybook/preview'
import { useState } from 'react'
import { ConnectorIcon } from '@/components/ConnectorIcon'
import { RadioCards, type RadioCard } from './RadioCards'

function Cards(props: { label: string; options: RadioCard<string>[]; columns?: 2 | 3 }) {
  const [value, setValue] = useState(props.options[0].value)
  return <RadioCards {...props} value={value} onValueChange={setValue} />
}

const meta = preview.meta({
  render: () => (
    <Cards
      label="Reads from"
      options={[
        { value: 'connection', title: 'A connection', hint: 'Tables of a database or a REST API.' },
        { value: 'volume', title: 'Files of a volume', hint: 'CSV, JSON or Parquet files.' },
        { value: 'python', title: 'Python code', hint: 'A function that yields the rows.' },
      ]}
    />
  ),
})

export const WithHints = meta.story()

export const TwoColumns = meta.story({
  render: () => (
    <Cards
      label="Code from"
      columns={2}
      options={[
        { value: 'workspace', title: 'Workspace', hint: 'Runs take the version published last.' },
        { value: 'git', title: 'Git', hint: 'Each run takes the latest commit.' },
      ]}
    />
  ),
})

export const WithIcons = meta.story({
  render: () => (
    <Cards
      label="Type"
      options={[
        { value: 'postgres', title: 'PostgreSQL' },
        { value: 'mysql', title: 'MySQL / MariaDB' },
        { value: 's3', title: 'S3-compatible storage' },
        { value: 'rest_api', title: 'REST API' },
        { value: 'custom', title: 'Custom' },
      ].map((option) => ({ ...option, icon: <ConnectorIcon kind={option.value} /> }))}
    />
  ),
})
