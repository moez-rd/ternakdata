import Link from "@docusaurus/Link";
import Heading from "@theme/Heading";
import Layout from "@theme/Layout";
import styles from "./index.module.css";

const FEATURES = [
  {
    title: "Projects & Catalogs",
    details: "Isolate work into projects with dedicated Iceberg catalogs, buckets and role-based access.",
    link: "/projects-and-catalogs",
  },
  {
    title: "Ingestions",
    details: "Copy PostgreSQL tables and REST API resources into Iceberg with replace, append or incremental merge.",
    link: "/ingestion",
  },
  {
    title: "dbt Transformations",
    details: "Run dbt projects straight from Git on Spark Connect to build staging views, marts and data tests.",
    link: "/transformations",
  },
  {
    title: "Jobs & Schedules",
    details: "Run ingestions, transformations, and your own Python files and notebooks, on schedules or after each other, with retries.",
    link: "/jobs-and-runs",
  },
  {
    title: "Query & Data sharing",
    details: "Query tables with Spark SQL in the console or publish parameterized JSON and CSV query endpoints.",
    link: "/data-sharing",
  },
  {
    title: "AI Agents & MCP",
    details: "Issue scoped service account tokens for applications and AI agents over REST or MCP.",
    link: "/agents-and-mcp",
  },
];

export default function Home() {
  return (
    <Layout description="Self-hosted lakehouse on Apache Iceberg, Spark Connect and dbt.">
      <main className="container margin-vert--xl">
        <header className={styles.hero}>
          <Heading as="h1" className={styles.title}>
            Ternakdata
            <span className={styles.subtitle}>Self-hosted lakehouse</span>
          </Heading>
          <p className={styles.tagline}>
            Copy databases and REST APIs into Apache Iceberg, transform with dbt on Spark, and serve data to people,
            apps and AI agents.
          </p>
          <div className={styles.actions}>
            <Link className="button button--primary button--lg" to="/quickstart">
              Quickstart
            </Link>
            <Link className="button button--secondary button--lg" to="/overview">
              Overview
            </Link>
          </div>
        </header>
        <section className={styles.features}>
          {FEATURES.map((feature) => (
            <Link key={feature.link} to={feature.link} className={styles.feature}>
              <Heading as="h2" className={styles.featureTitle}>
                {feature.title}
              </Heading>
              <p className={styles.featureDetails}>{feature.details}</p>
            </Link>
          ))}
        </section>
      </main>
    </Layout>
  );
}
