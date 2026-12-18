import preview from '#.storybook/preview'
import { useState } from 'react'
import { buttonStyles } from '@/lib/styles'
import { Icon } from '@/components/Icon'
import { COMBOBOX_FOOTER_ITEM, Combobox } from './Combobox'

interface Project {
  slug: string
  name: string
}

const PROJECTS: Project[] = [
  { slug: 'sales-analytics', name: 'sales-analytics' },
  { slug: 'marketing', name: 'marketing' },
  { slug: 'warehouse-ops', name: 'warehouse-ops' },
  { slug: 'finance', name: 'finance' },
]

function Example({ footer }: { footer: boolean }) {
  const [value, setValue] = useState<Project | null>(PROJECTS[0])
  return (
    <Combobox
      items={PROJECTS}
      value={value}
      onValueChange={setValue}
      itemToLabel={(project) => project.name}
      itemKey={(project) => project.slug}
      trigger={
        <>
          {value?.name ?? 'Select a project'}
          <Icon name="chevrons-up-down" className="text-muted" />
        </>
      }
      triggerLabel={`Project: ${value?.name ?? 'none'}`}
      triggerClassName={buttonStyles('quiet')}
      filterLabel="Filter projects"
      empty="No matching projects"
      footer={
        footer
          ? (close) => (
              <a href="#all" className={COMBOBOX_FOOTER_ITEM} onClick={close}>
                <Icon name="projects" />
                All projects
              </a>
            )
          : undefined
      }
    />
  )
}

const meta = preview.meta({
  render: () => <Example footer />,
})

/** A button that opens a filterable list; type to filter, arrows and Enter to pick. */
export const WithFooter = meta.story()

export const ListOnly = meta.story({ render: () => <Example footer={false} /> })
