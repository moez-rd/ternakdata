import type { SidebarsConfig } from "@docusaurus/plugin-content-docs";

const doc = (id: string, label: string) => ({ type: "doc" as const, id, label });

const sidebars: SidebarsConfig = {
  docs: [
    { type: "category", label: "Start", collapsible: false, items: [doc("overview", "Overview"), doc("quickstart", "Quickstart")] },
    {
      type: "category",
      label: "Guide",
      collapsible: false,
      items: [
        doc("projects-and-catalogs", "Projects & Catalogs"),
        doc("ingestion", "Connections & Ingestions"),
        doc("transformations", "Transformations"),
        doc("jobs-and-runs", "Jobs & Runs"),
        doc("query", "Query"),
        doc("data-sharing", "Data sharing"),
        doc("agents-and-mcp", "AI Agents & MCP"),
      ],
    },
    {
      type: "category",
      label: "Administration",
      collapsible: false,
      items: [doc("authentication", "Authentication & Users"), doc("configuration", "Configuration")],
    },
    {
      type: "category",
      label: "Examples",
      collapsible: false,
      items: [
        doc("examples/source-postgres", "PostgreSQL Source"),
        doc("examples/source-rest-api", "REST API Source"),
        doc("examples/dbt-shop", "dbt Shop"),
        doc("examples/idp-keycloak", "Keycloak IdP"),
      ],
    },
    {
      type: "category",
      label: "Reference",
      collapsible: false,
      items: [doc("rest-api", "REST API"), doc("architecture", "Architecture")],
    },
  ],
};

export default sidebars;
