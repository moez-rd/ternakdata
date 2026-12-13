// Runs scripts/setup-env.sh and scripts/setup-env.ps1 on a small .env.example.
// `bun test scripts`. A shell that is not installed is skipped.
import { describe, expect, setDefaultTimeout, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

setDefaultTimeout(60_000);

const EXAMPLE = "# comment\nPORT=5432\nPASSWORD=change-me-random-password\nTOKEN=change-me-long-random-string\n";

const shells: [string, string[]][] = [
  ["sh", ["sh", join(import.meta.dir, "setup-env.sh")]],
  ["pwsh", ["pwsh", "-NoProfile", "-File", join(import.meta.dir, "setup-env.ps1")]],
  ["powershell", ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", join(import.meta.dir, "setup-env.ps1")]],
];

for (const [shell, command] of shells) {
  describe.skipIf(!Bun.which(shell))(shell, () => {
    const folder = () => {
      const dir = mkdtempSync(join(tmpdir(), "setup-env-"));
      writeFileSync(join(dir, ".env.example"), EXAMPLE);
      return dir;
    };
    const run = (dir: string, ...args: string[]) =>
      Bun.spawnSync([...command, ...args, dir], { stdout: "pipe", stderr: "pipe" });
    const values = (dir: string) =>
      Object.fromEntries(
        readFileSync(join(dir, ".env"), "utf8")
          .split(/\r?\n/)
          .filter((line) => /^[A-Za-z_]\w*=/.test(line))
          .map((line) => [line.slice(0, line.indexOf("=")), line.slice(line.indexOf("=") + 1)]),
      );

    test("fills placeholders with random values and never prints them", () => {
      const dir = folder();
      const result = run(dir);

      expect(result.exitCode).toBe(0);
      const env = values(dir);
      expect(env.PORT).toBe("5432");
      expect(env.PASSWORD).toMatch(/^[0-9a-f]{64}$/);
      expect(env.TOKEN).toMatch(/^[0-9a-f]{64}$/);
      expect(env.TOKEN).not.toBe(env.PASSWORD);
      expect(result.stdout.toString()).not.toContain(env.PASSWORD);
    });

    test("keeps existing values and adds missing keys", () => {
      const dir = folder();
      writeFileSync(join(dir, ".env"), "PORT=6000\nPASSWORD=mine\n");

      expect(run(dir).exitCode).toBe(0);

      const env = values(dir);
      expect(env.PORT).toBe("6000");
      expect(env.PASSWORD).toBe("mine");
      expect(env.TOKEN).toMatch(/^[0-9a-f]{64}$/);
    });

    test("--check exits 1 while .env is incomplete, and changes nothing", () => {
      const dir = folder();
      expect(run(dir, "--check").exitCode).toBe(1);

      writeFileSync(join(dir, ".env"), "PORT=5432\nPASSWORD=change-me-x\nTOKEN=t\n");
      expect(run(dir, "--check").exitCode).toBe(1);
      expect(values(dir).PASSWORD).toBe("change-me-x");

      expect(run(dir).exitCode).toBe(0);
      expect(run(dir, "--check").exitCode).toBe(0);
    });

    test("--force recreates .env with new secrets", () => {
      const dir = folder();
      writeFileSync(join(dir, ".env"), "PORT=6000\nPASSWORD=mine\nTOKEN=t\n");

      expect(run(dir, "--force").exitCode).toBe(0);

      const env = values(dir);
      expect(env.PORT).toBe("5432");
      expect(env.PASSWORD).toMatch(/^[0-9a-f]{64}$/);
    });
  });
}
