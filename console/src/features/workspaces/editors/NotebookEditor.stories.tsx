import { expect, userEvent, within } from 'storybook/test'
import preview from '#.storybook/preview'
import { NotebookEditor } from './NotebookEditor'

const cell = (cell_type: string, id: string, source: string, metadata = {}) => ({ cell_type, id, metadata, source })

const NOTEBOOK = JSON.stringify({
  nbformat: 4,
  nbformat_minor: 5,
  metadata: { kernelspec: { language: 'python' } },
  cells: [
    cell('markdown', 'intro', '# Daily sales\nOrders of **one day**, grouped by size band.'),
    cell('code', 'parameters', 'day = None\nmin_items = 1', { tags: ['parameters'] }),
    cell(
      'code',
      'bands',
      "create or replace table daily_sales as\nselect order_id,\n       case when items >= 10 then 'large' else 'small' end as size_band\nfrom lab.shop.orders",
      { language: 'sql' },
    ),
    cell('markdown', 'empty', ''),
    cell('raw', 'raw', 'A raw cell: neither code nor markdown.'),
  ],
})

const meta = preview.meta({
  component: NotebookEditor,
  parameters: { layout: 'fullscreen' },
  args: {
    initial: NOTEBOOK,
    fileType: { extension: '.ipynb', media_type: 'application/x-ipynb+json', editor: 'notebook', language: 'python' },
    label: 'daily_sales.ipynb',
    onChange: () => {},
  },
})

/** No buttons but those after the last cell. The pointer or the focus on a cell, or between
 * two, brings theirs. */
export const AtRest = meta.story()

/** The accent border and number, and the cell's buttons on its edge. */
export const Focused = meta.story({
  play: async ({ canvasElement }) => {
    await userEvent.click(within(canvasElement).getAllByRole('textbox', { name: 'Cell 3, sql' })[0]!)
  },
})

export const EditingMarkdown = meta.story({
  play: async ({ canvasElement }) => {
    const text = within(canvasElement).getAllByRole('group', { name: /Cell 1, markdown/ })[0]!
    text.focus()
    await userEvent.keyboard('{Enter}')
    await expect(within(canvasElement).getByRole('textbox', { name: 'Cell 1, markdown' })).toHaveFocus()
  },
})

/** A cell added between two takes the focus. */
export const AddedBetween = meta.story({
  play: async ({ canvasElement }) => {
    within(canvasElement).getAllByRole('button', { name: 'Add SQL cell after cell 2' })[0]!.focus()
    await userEvent.keyboard('{Enter}')
    await expect(within(canvasElement).getByRole('textbox', { name: 'Cell 3, sql' })).toHaveFocus()
  },
})

export const Empty = meta.story({
  args: { initial: JSON.stringify({ nbformat: 4, nbformat_minor: 5, metadata: {}, cells: [] }) },
})
