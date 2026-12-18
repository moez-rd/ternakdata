import addonA11y from '@storybook/addon-a11y'
import addonDocs from '@storybook/addon-docs'
import addonThemes, { withThemeByClassName } from '@storybook/addon-themes'
import { definePreview } from '@storybook/react-vite'
import '@/index.css'

export default definePreview({
  addons: [addonDocs(), addonA11y(), addonThemes()],
  decorators: [
    // Docs pages keep Storybook's own white background, so each story brings the
    // console's page colors with it.
    (Story) => (
      <div className="bg-bg p-4 text-text">
        <Story />
      </div>
    ),
    // The same classes the console sets on <html> to force a theme (see src/index.css).
    withThemeByClassName({ themes: { light: 'light', dark: 'dark' }, defaultTheme: 'light' }),
  ],
  parameters: {
    layout: 'padded',
    // Fail the a11y panel, and the tests, on any violation, such as low contrast.
    a11y: { test: 'error' },
  },
  tags: ['autodocs'],
})
