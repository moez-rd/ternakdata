import type * as Preset from "@docusaurus/preset-classic";
import type { Config } from "@docusaurus/types";
import { themes as prismThemes } from "prism-react-renderer";

const repo = "https://github.com/moez-rd/ternakdata";

const config: Config = {
  title: "Ternakdata",
  tagline: "Self-hosted lakehouse on Apache Iceberg, Spark Connect and dbt.",
  favicon: "brand/mark.svg",
  url: "https://moez-rd.github.io",
  baseUrl: "/ternakdata/",
  trailingSlash: false,
  onBrokenLinks: "throw",
  // The site's own files sit beside the Markdown; `public/` holds the logo.
  staticDirectories: ["public"],
  markdown: {
    format: "detect",
    hooks: { onBrokenMarkdownLinks: "throw" },
  },
  presets: [
    [
      "classic",
      {
        docs: {
          path: ".",
          routeBasePath: "/",
          sidebarPath: "./sidebars.ts",
          exclude: ["node_modules/**", "build/**", "src/**", "public/**", ".docusaurus/**", "agents/**"],
          editUrl: `${repo}/edit/main/docs/`,
          showLastUpdateTime: true,
        },
        blog: false,
        theme: { customCss: "./src/css/custom.css" },
      } satisfies Preset.Options,
    ],
  ],
  plugins: [
    [
      "@scalar/docusaurus",
      {
        label: "API",
        route: "/api",
        // The navbar's Reference leads to rest-api.md, which links here.
        showNavLink: false,
        // The page loads Scalar from this CDN; pinned so a release cannot change the page unseen.
        cdn: "https://cdn.jsdelivr.net/npm/@scalar/api-reference@1.88.0",
        configuration: {
          // Written by `bun run docs:openapi` from the control plane's code.
          url: "/ternakdata/openapi.json",
          // A static site cannot call a reader's control plane: its own /docs can.
          hideTestRequestButton: true,
          hideClientButton: true,
          showDeveloperTools: "never",
          agent: { disabled: true },
        },
      },
    ],
  ],
  themes: [
    [
      "@easyops-cn/docusaurus-search-local",
      { hashed: true, docsDir: ".", docsRouteBasePath: "/", indexBlog: false, highlightSearchTermsOnTargetPage: true },
    ],
  ],
  themeConfig: {
    colorMode: { respectPrefersColorScheme: true },
    navbar: {
      title: "",
      logo: { alt: "Ternakdata", src: "brand/logo.svg", srcDark: "brand/logo-dark.svg" },
      items: [
        { type: "html", position: "left", value: '<span class="badge badge--warning">unstable</span>' },
        { to: "/overview", label: "Guide", position: "left" },
        { to: "/authentication", label: "Admin", position: "left" },
        { to: "/examples/source-postgres", label: "Examples", position: "left" },
        { to: "/rest-api", label: "Reference", position: "left" },
        { href: repo, label: "GitHub", position: "right" },
      ],
    },
    footer: {
      copyright:
        'Built with ❤️ by <a href="https://github.com/moez-rd">moez-rd</a>. Powered by <a href="https://docusaurus.io">Docusaurus</a>.',
    },
    docs: { sidebar: { hideable: true } },
    tableOfContents: { minHeadingLevel: 2, maxHeadingLevel: 3 },
    prism: { theme: prismThemes.github, darkTheme: prismThemes.dracula, additionalLanguages: ["bash", "sql"] },
  } satisfies Preset.ThemeConfig,
};

export default config;
