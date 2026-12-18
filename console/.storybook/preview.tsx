import addonA11y from '@storybook/addon-a11y'
import addonDocs from '@storybook/addon-docs'
import addonThemes, { withThemeByClassName } from '@storybook/addon-themes'
import { definePreview } from '@storybook/react-vite'
import '@/index.css'
import { ThemedDocsContainer } from './ThemedDocsContainer'

export default definePreview({
  addons: [addonDocs(), addonA11y(), addonThemes()],
  decorators: [
    // Docs pages keep Storybook's own white background, so each story brings the
    // console's page colors with it. "side-by-side" renders the story twice: the dark
    // tokens follow the `.dark` class on any element, so the right pane is dark while
    // <html> stays light. Popups portalled to <body> still follow <html>.
    (Story, { globals }) =>
      globals.theme === 'side-by-side' ? (
        <div className="grid grid-cols-2">
          {['light', 'dark'].map((theme) => (
            <div key={theme} className={`${theme} bg-bg p-4 text-text`}>
              <p className="mb-3 text-xs text-muted">{theme}</p>
              <Story />
            </div>
          ))}
        </div>
      ) : (
        <div className="bg-bg p-4 text-text">
          <Story />
        </div>
      ),
    // The same classes the console sets on <html> to force a theme (see src/index.css).
    withThemeByClassName({
      themes: { light: 'light', dark: 'dark', 'side-by-side': 'light' },
      defaultTheme: 'light',
    }),
  ],
  parameters: {
    layout: 'padded',
    docs: { container: ThemedDocsContainer },
    // Fail the a11y panel, and the tests, on any violation, such as low contrast.
    a11y: { test: 'error' },
  },
  tags: ['autodocs'],
})
