import preview from '#.storybook/preview'
import { buttonStyles } from '@/lib/styles'
import { Icon } from '@/components/Icon'
import { Tooltip, TooltipProvider } from './Tooltip'

const meta = preview.meta({
  component: Tooltip,
  render: (args) => (
    <TooltipProvider>
      <div className="flex gap-2 p-8">
        <Tooltip {...args}>
          <button type="button" aria-label="Catalog" className={buttonStyles('quiet', '', { iconOnly: true })}>
            <Icon name="catalog" />
          </button>
        </Tooltip>
      </div>
    </TooltipProvider>
  ),
  args: { label: 'Catalog', side: 'right', children: <span /> },
})

/** On hover or focus. The button keeps its own `aria-label`: a tooltip is never the only name. */
export const Right = meta.story()

export const Top = meta.story({ args: { side: 'top' } })
