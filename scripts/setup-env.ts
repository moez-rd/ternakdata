/**
 * Creates .env files from .env.example. Safe to run repeatedly.
 *
 *   bun run setup-env              create or complete the .env files
 *   bun run setup-env --check      only check, change nothing
 *   bun run setup-env -f|--force   recreate every .env from .env.example,
 *                                  overwriting existing values and secrets
 *
 * Rules:
 * - A missing .env is copied from .env.example.
 * - Keys in .env.example that are missing from .env are added.
 * - A secret gets a random value only while it is empty or equal to the
 *   placeholder in .env.example. Existing values are never overwritten,
 *   except with --force.
 * - Derived values (for example DATABASE_URL) always follow the root .env.
 * - Secret values are never printed.
 */

// Bun has no path API of its own. node:path is implemented natively by Bun,
// so it needs neither Node.js nor an extra package.
import { join } from "node:path";

const ROOT = join(import.meta.dir, "..");
const args = process.argv.slice(2);
const CHECK = args.includes("--check");
const FORCE = args.includes("-f") || args.includes("--force");

const unknown = args.filter((arg) => !["--check", "-f", "--force"].includes(arg));
if (unknown.length > 0 || (CHECK && FORCE)) {
  console.error(
    unknown.length > 0
      ? `✗ Unknown option: ${unknown.join(" ")}`
      : "✗ --check and --force cannot be used together",
  );
  console.error("Usage: bun run setup-env [--check | -f | --force]");
  process.exit(1);
}

type Values = Map<string, string>;

interface Target {
  /** Paths relative to the repo root */
  example: string;
  env: string;
  /** Keys that get a random value while they are still a placeholder */
  secrets: string[];
  /** Values derived from the root .env */
  derive?: (root: Values) => Record<string, string>;
}

// These defaults must match the `${VAR:-...}` defaults in compose.yaml.
const get = (values: Values, key: string, fallback: string) =>
  values.get(key) || fallback;

const TARGETS: Target[] = [
  {
    example: ".env.example",
    env: ".env",
    secrets: [
      "POSTGRES_PASSWORD",
      "LAKEKEEPER_DB_PASSWORD",
      "CONTROL_PLANE_DB_PASSWORD",
      "LAKEKEEPER_ENCRYPTION_KEY",
      "RUSTFS_SECRET_KEY",
      "SECRETS_ENCRYPTION_KEY",
      "INTERNAL_TOKEN",
    ],
  },
  {
    example: "control-plane/.env.example",
    env: "control-plane/.env",
    secrets: [],
    derive: (root) => {
      // The `ternakdata` role is created by deploy/compose/postgres/01-create-databases.sh.
      const password = encodeURIComponent(get(root, "CONTROL_PLANE_DB_PASSWORD", ""));
      const pgPort = get(root, "POSTGRES_PORT", "5432");
      const lkPort = get(root, "LAKEKEEPER_PORT", "8181");
      const s3Port = get(root, "RUSTFS_PORT", "9000");
      const sparkPort = get(root, "SPARK_CONNECT_PORT", "15002");
      // 127.0.0.1, not localhost: compose binds IPv4 only, and on Windows `localhost`
      // tries IPv6 (::1) first, which costs about 2 seconds per new database connection.
      return {
        DATABASE_URL: `postgresql+asyncpg://ternakdata:${password}@127.0.0.1:${pgPort}/ternakdata`,
        LAKEKEEPER_URL: `http://127.0.0.1:${lkPort}`,
        // RustFS root credentials for now; a dedicated RustFS user comes later.
        S3_ENDPOINT: `http://127.0.0.1:${s3Port}`,
        S3_ACCESS_KEY: get(root, "RUSTFS_ACCESS_KEY", ""),
        S3_SECRET_KEY: get(root, "RUSTFS_SECRET_KEY", ""),
        SPARK_CONNECT_URL: `sc://127.0.0.1:${sparkPort}`,
        SECRETS_ENCRYPTION_KEY: get(root, "SECRETS_ENCRYPTION_KEY", ""),
        INTERNAL_TOKEN: get(root, "INTERNAL_TOKEN", ""),
      };
    },
  },
  {
    example: "orchestrator/.env.example",
    env: "orchestrator/.env",
    secrets: [],
    derive: (root) => {
      const password = encodeURIComponent(get(root, "CONTROL_PLANE_DB_PASSWORD", ""));
      const pgPort = get(root, "POSTGRES_PORT", "5432");
      return {
        // The control plane's database and role: the orchestrator works on its runs.
        DATABASE_URL: `postgres://ternakdata:${password}@127.0.0.1:${pgPort}/ternakdata`,
        INTERNAL_TOKEN: get(root, "INTERNAL_TOKEN", ""),
      };
    },
  },
];

// --- Reading and writing env files, keeping comments and order intact -------

const LINE = /^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/;

class EnvFile {
  constructor(
    public lines: string[],
    public eol: string,
  ) {}

  static async read(path: string): Promise<EnvFile> {
    const text = await Bun.file(path).text();
    const eol = text.includes("\r\n") ? "\r\n" : "\n";
    const lines = text.split(/\r?\n/);
    if (lines.at(-1) === "") lines.pop();
    return new EnvFile(lines, eol);
  }

  clone(): EnvFile {
    return new EnvFile([...this.lines], this.eol);
  }

  values(): Values {
    const values: Values = new Map();
    for (const line of this.lines) {
      const match = LINE.exec(line);
      if (match) values.set(match[1], unquote(match[2]));
    }
    return values;
  }

  set(key: string, value: string) {
    const line = `${key}=${quote(value)}`;
    const index = this.lines.findIndex((l) => LINE.exec(l)?.[1] === key);
    if (index >= 0) this.lines[index] = line;
    else this.lines.push(line);
  }

  async write(path: string) {
    await Bun.write(path, this.lines.join(this.eol) + this.eol);
  }
}

function unquote(raw: string): string {
  const value = raw.trim();
  if (value.startsWith('"') && value.endsWith('"') && value.length >= 2) {
    return value.slice(1, -1).replace(/\\(["\\])/g, "$1");
  }
  if (value.startsWith("'") && value.endsWith("'") && value.length >= 2) {
    return value.slice(1, -1);
  }
  // A trailing comment only counts when whitespace precedes the #
  return value.split(/\s+#/)[0].trim();
}

function quote(value: string): string {
  if (/^[A-Za-z0-9_\-.:/@+%=,]*$/.test(value)) return value;
  return `"${value.replace(/(["\\])/g, "\\$1")}"`;
}

function randomSecret(bytes = 32): string {
  const buffer = crypto.getRandomValues(new Uint8Array(bytes));
  return buffer.toBase64({ alphabet: "base64url", omitPadding: true });
}

// --- Process each target -----------------------------------------------------

let rootValues: Values | undefined;
let problems = 0;

for (const target of TARGETS) {
  const examplePath = join(ROOT, target.example);
  const envPath = join(ROOT, target.env);

  if (!(await Bun.file(examplePath).exists())) {
    console.error(`✗ ${target.example} not found`);
    process.exit(1);
  }

  const example = await EnvFile.read(examplePath);
  const exampleValues = example.values();
  const changes: string[] = [];
  const issues: string[] = [];

  const exists = await Bun.file(envPath).exists();
  let env = exists && !FORCE ? await EnvFile.read(envPath) : undefined;
  if (!env) {
    if (CHECK) {
      issues.push("missing");
    } else {
      env = example.clone();
      changes.push(`${exists ? "recreated" : "created"} from ${target.example}`);
    }
  }

  if (env) {
    let values = env.values();

    // New keys in .env.example that .env does not have yet
    for (const [key, value] of exampleValues) {
      if (values.has(key)) continue;
      if (CHECK) issues.push(`${key} is missing`);
      else {
        env.set(key, value);
        changes.push(`${key} added`);
      }
    }
    values = env.values();

    // Secrets that are still empty or a placeholder
    for (const key of target.secrets) {
      const value = values.get(key);
      const isPlaceholder = !value || value === exampleValues.get(key);
      if (!isPlaceholder) continue;
      if (CHECK) issues.push(`${key} is still a placeholder`);
      else {
        env.set(key, randomSecret());
        changes.push(`${key} set to a random value`);
      }
    }

    // Values derived from the root .env
    if (target.derive) {
      if (!rootValues) {
        issues.push("cannot be checked because the root .env is missing");
      } else {
        for (const [key, expected] of Object.entries(target.derive(rootValues))) {
          if (values.get(key) === expected) continue;
          if (CHECK) issues.push(`${key} does not match the root .env`);
          else {
            env.set(key, expected);
            changes.push(`${key} synced with the root .env`);
          }
        }
      }
    }

    if (!CHECK && changes.length > 0) await env.write(envPath);
    if (target.env === ".env") rootValues = env.values();
  }

  if (issues.length > 0) {
    problems += issues.length;
    console.log(`✗ ${target.env}`);
    for (const issue of issues) console.log(`    ${issue}`);
  } else if (changes.length > 0) {
    console.log(`✓ ${target.env}`);
    for (const change of changes) console.log(`    ${change}`);
  } else {
    console.log(`✓ ${target.env} is complete`);
  }
}

if (problems > 0) {
  if (CHECK) console.log("\nRun `bun run setup-env` to fix this.");
  process.exit(1);
}

// PostgreSQL only applies passwords when its volume is first created.
if (FORCE) console.log("\nRun `docker compose down -v` so the database uses the new passwords.");
