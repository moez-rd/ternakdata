import { defineConfig } from "vitepress";

export default defineConfig({
  title: "Ternakdata",
  description: "Self-hosted lakehouse on Apache Iceberg, Spark Connect and dbt.",
  base: "/ternakdata/",
  cleanUrls: true,
  lastUpdated: true,
  head: [["link", { rel: "icon", type: "image/svg+xml", href: "/ternakdata/brand/mark.svg" }]],
  themeConfig: {
    logo: { light: "/brand/logo.svg", dark: "/brand/logo-dark.svg", alt: "Ternakdata" },
    siteTitle: false,
    nav: [
      { text: "Guide", link: "/overview" },
      { text: "Admin", link: "/authentication" },
      { text: "Examples", link: "/examples/source-postgres" },
      { text: "Reference", link: "/rest-api" },
    ],
    sidebar: [
      {
        text: "Start",
        items: [
          { text: "Overview", link: "/overview" },
          { text: "Quickstart", link: "/quickstart" },
        ],
      },
      {
        text: "Guide",
        items: [
          { text: "Projects & Catalogs", link: "/projects-and-catalogs" },
          { text: "Connections & Ingestions", link: "/ingestion" },
          { text: "Transformations", link: "/transformations" },
          { text: "Jobs & Runs", link: "/jobs-and-runs" },
          { text: "Query", link: "/query" },
          { text: "Data sharing", link: "/data-sharing" },
          { text: "AI Agents & MCP", link: "/agents-and-mcp" },
        ],
      },
      {
        text: "Administration",
        items: [
          { text: "Authentication & Users", link: "/authentication" },
          { text: "Configuration", link: "/configuration" },
        ],
      },
      {
        text: "Examples",
        items: [
          { text: "PostgreSQL Source", link: "/examples/source-postgres" },
          { text: "REST API Source", link: "/examples/source-rest-api" },
          { text: "dbt Shop", link: "/examples/dbt-shop" },
          { text: "Keycloak IdP", link: "/examples/idp-keycloak" },
        ],
      },
      {
        text: "Reference",
        items: [
          { text: "REST API", link: "/rest-api" },
          { text: "Architecture", link: "/architecture" },
        ],
      },
    ],
    search: {
      provider: "local",
    },
    outline: {
      level: [2, 3],
    },
    editLink: {
      pattern: "https://github.com/moez-rd/ternakdata/edit/main/docs/:path",
      text: "Edit this page on GitHub",
    },
    socialLinks: [{ icon: "github", link: "https://github.com/moez-rd/ternakdata" }],
  },
});
