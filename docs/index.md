---
layout: home

hero:
  name: Ternakdata
  text: Self-hosted lakehouse
  tagline: Copy databases and REST APIs into Apache Iceberg, transform with dbt on Spark, and serve data to people, apps and AI agents.
  actions:
    - theme: brand
      text: Quickstart
      link: /quickstart
    - theme: alt
      text: Overview
      link: /overview

features:
  - title: Projects & Catalogs
    details: Isolate work into projects with dedicated Iceberg catalogs, buckets and role-based access.
    link: /projects-and-catalogs
  - title: Ingest Pipelines
    details: Copy PostgreSQL tables and REST API resources into Iceberg with replace, append or incremental merge.
    link: /connections-and-pipelines
  - title: dbt Transformations
    details: Run dbt projects straight from Git on Spark Connect to build staging views, marts and data tests.
    link: /transformations
  - title: Jobs & Schedules
    details: Run pipelines and transformations on cron schedules or after upstream runs succeed, with retries.
    link: /jobs-and-runs
  - title: SQL & Data Endpoints
    details: Query tables with Spark SQL in the console or publish parameterized JSON and CSV endpoints.
    link: /queries-and-endpoints
  - title: AI Agents & MCP
    details: Issue scoped service account tokens for applications and AI agents over REST or MCP.
    link: /agents-and-mcp
---
