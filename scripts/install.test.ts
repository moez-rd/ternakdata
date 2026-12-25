// Runs scripts/install.sh and scripts/install.ps1 from this clone, with a Docker that only says
// what a test wants and notes what it was asked (fake-docker.ts): when the recovery password is
// shown, and what comes before an upgrade and after one that fails. Both pass the same tests.
// `bun test scripts`. A shell that is not installed is skipped.
import { afterAll, beforeAll, describe, expect, setDefaultTimeout, test } from "bun:test";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";

setDefaultTimeout(60_000);

const PASSWORD = "the-recovery-password";
const RESTORE = "restore the backup made before this upgrade, of 2026-12-24 11:00:00 UTC:\n";
const IMAGE = "ghcr.io/moez-rd/ternakdata/backup:latest";

// The fake Docker, on the PATH of every run, and copies of the installers.
const bin = mkdtempSync(join(tmpdir(), "install-docker-"));
const homes: string[] = [];

// This machine may run a Ternakdata: a new install gets a default port that is free here.
const listener = Bun.listen({ hostname: "127.0.0.1", port: 0, socket: { data() {} } });
const port = listener.port;
listener.stop(true);
const copy = (name: string, asked: string) => {
  const script = readFileSync(join(import.meta.dir, name), "utf8");
  if (!script.includes(asked)) throw new Error(`${name} no longer says ${asked}`);
  writeFileSync(join(bin, name), script.replace(asked, asked.replace("8000", String(port))));
  return join(bin, name);
};
const installSh = copy("install.sh", '"Control plane port" 8000');
const installPs1 = copy("install.ps1", "'Control plane port' 8000");

beforeAll(() => {
  // Without a Bun program's own reading of .env: the fake would take the install's for the shell's.
  const built = Bun.spawnSync(
    [
      ...[process.execPath, "build", "--compile", "--no-compile-autoload-dotenv"],
      ...[join(import.meta.dir, "fake-docker.ts"), "--outfile", join(bin, "docker")],
    ],
    { stderr: "pipe" },
  );
  if (built.exitCode !== 0) throw new Error(built.stderr.toString());
});
afterAll(() => {
  for (const dir of [bin, ...homes]) rmSync(dir, { recursive: true, force: true });
});

const shells: [string, string[]][] = [
  ["sh", ["sh", installSh]],
  ["pwsh", ["pwsh", "-NoProfile", "-File", installPs1]],
  ["powershell", ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", installPs1]],
];

// Without what is of this machine's Ternakdata: `bun test` reads the clone's .env into it.
const outside = Object.fromEntries(
  Object.entries(process.env).filter(([name]) => !/^(COMPOSE|BACKUP|TERNAKDATA|CONTROL_PLANE|KEYCLOAK)_/.test(name)),
);

// A server, and what Docker says there.
const server = (command: string[]) => {
  // With a space in every path.
  const home = mkdtempSync(join(tmpdir(), "install -"));
  homes.push(home);
  const dir = join(home, "ternakdata");
  writeFileSync(join(home, "calls"), "");
  writeFileSync(join(home, "given"), "");
  const read = (file: string) => readFileSync(join(home, file), "utf8");
  return {
    dir,
    calls: () => read("calls"),
    // What the backup got. PowerShell's empty input is a line's end: what matters is in sh.
    given: () => read("given"),
    got: () => read("given").replace(/^stdin=\d+ /, ""),
    // An install that is there, with these lines in .env.
    installed: (...lines: string[]) => {
      mkdirSync(dir);
      writeFileSync(join(dir, "compose.yaml"), "installed\n");
      writeFileSync(join(dir, ".env"), lines.map((line) => `${line}\n`).join(""));
    },
    files: () =>
      Object.fromEntries(readdirSync(dir).map((name) => [name, readFileSync(join(dir, name), "utf8")])),
    value: (name: string) => readFileSync(join(dir, ".env"), "utf8").match(new RegExp(`^${name}=(.*)$`, "m"))?.[1] ?? "",
    install: (docker: Record<string, string> = {}, run: string[] = command, script?: string) => {
      const result = Bun.spawnSync(run, {
        cwd: home,
        stdin: script === undefined ? "ignore" : Buffer.from(script),
        stdout: "pipe",
        stderr: "pipe",
        env: {
          ...outside,
          PATH: bin + delimiter + process.env.PATH,
          TERNAKDATA_YES: "1",
          TERNAKDATA_SOURCE: join(import.meta.dir, ".."),
          CALLS: join(home, "calls"),
          GIVEN: join(home, "given"),
          SERVICES: "postgres\nrustfs\nbackup",
          CONTAINER: "the-container",
          MISSING: "none",
          NOW_STATUS: "0",
          PULL_STATUS: "0",
          UP_STATUS: "0",
          ...docker,
        },
      });
      const output = (result.stdout.toString() + result.stderr.toString()).replaceAll("\r\n", "\n");
      return { code: result.exitCode, output };
    },
  };
};

const KEPT = `BACKUP_RECOVERY_PASSWORD=${PASSWORD}`;
const ON = [KEPT, "BACKUP_FOLDER='/mnt/backups'"];

for (const [shell, command] of shells) {
  describe.skipIf(!Bun.which(shell))(`install, ${shell}`, () => {
    const start = () => server(command);
    const restore = shell === "sh" ? "restore.sh | sh" : "restore.ps1 | iex";
    const and = shell === "sh" ? " &&" : ";";

    test("shows the recovery password at the end of a new install", () => {
      const { calls, value, install } = start();

      const { code, output } = install();

      expect({ code, output }).toMatchObject({ code: 0 });
      const password = value("BACKUP_RECOVERY_PASSWORD");
      expect(password).toMatch(/^[0-9a-f]{64}$/);
      expect(output).toContain("Save it outside this server now:\n\n  " + password + "\n");
      expect(output.indexOf("Next: ")).toBeLessThan(output.indexOf(password));
      expect(output.split(password)).toHaveLength(2);
      expect(calls()).not.toContain(password);
      expect(calls()).not.toContain("backup");
    });

    test("shows the password that an upgrade adds, of a version without backups", () => {
      const { calls, value, installed, install } = start();
      // A destination set ahead does not make that version back up.
      installed("BACKUP_FOLDER=/mnt/backups");

      const { code, output } = install({ SERVICES: "postgres\nrustfs" });

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(output).toContain("Warning: backups are off");
      expect(output).toContain("\n  " + value("BACKUP_RECOVERY_PASSWORD") + "\n");
      expect(calls()).not.toContain("compose run");
    });

    test("with backups off, warns and upgrades, and shows no password", () => {
      const { calls, installed, install } = start();
      installed(KEPT);

      const { code, output } = install();

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(output).toContain("Warning: backups are off");
      expect(output).not.toContain(PASSWORD);
      expect(output).not.toContain("Recovery password");
      expect(calls()).toContain("compose up -d --wait\n");
      expect(calls()).not.toContain("compose run");
    });

    test("with backups on, makes one before it changes anything, in the installed image", () => {
      const { calls, got, installed, files, install } = start();
      installed(...ON);

      const { code, output } = install();

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(got()).toBe("tag=installed compose=installed\n");
      expect(calls()).toContain("tag sha256:installed ghcr.io/moez-rd/ternakdata/backup:installed\n");
      expect(calls().indexOf("compose run --rm -T backup now")).toBeLessThan(calls().indexOf("compose pull"));
      expect(calls()).toContain("image rm ghcr.io/moez-rd/ternakdata/backup:installed\n");
      expect(files()["compose.yaml"]).not.toBe("installed\n");
      expect(output).not.toContain("Warning");
      expect(output).not.toContain(PASSWORD);
      expect(output).not.toContain("restore");
    });

    test("without a container, makes it with the image of the version in .env", () => {
      const { calls, got, installed, install } = start();
      installed(...ON);

      const { code, output } = install({ CONTAINER: "" });

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(calls()).toContain(`image inspect ${IMAGE}\n`);
      expect(calls()).not.toContain("tag sha256");
      expect(got()).toBe("tag= compose=installed\n");
    });

    const stops: [string, Record<string, string>, string][] = [
      ["the backup fails", { NOW_STATUS: "1" }, "The backup failed, as said above, so nothing was upgraded."],
      ["the installed backup image is gone", { CONTAINER: "", MISSING: IMAGE }, "is not on this server"],
    ];
    for (const [what, docker, message] of stops) {
      test(`stops when ${what}, and changes no file`, () => {
        const { dir, calls, installed, files, install } = start();
        installed(...ON);
        // As in a clone of the repository.
        writeFileSync(join(dir, ".env.example"), "KEPT=1\n");
        const before = files();

        const { code, output } = install(docker);

        expect(code).toBe(1);
        expect(output).toContain(message);
        expect(output).not.toContain("restore the backup");
        expect(files()).toEqual(before);
        expect(calls()).not.toMatch(/^compose (pull|up)/m);
      });
    }

    test("says how to restore when an upgrade fails after a backup", () => {
      const { installed, install } = start();
      installed(...ON);

      const { code, output } = install({ UP_STATUS: "1" });

      expect(code).toBe(1);
      expect(output).toContain("Ternakdata did not start");
      expect(output).toContain(RESTORE);
      expect(output).toContain(`ternakdata"${and} docker compose down -v --remove-orphans\n`);
      expect(output).toContain(restore);
      expect(output).toMatch(/ternakdata[/\\]\.env: keep that file/);
      expect(output).toContain("Do not run this installer again first");
      // Which would wipe the password too.
      expect(output).not.toContain("reinstall");
      expect(output).not.toContain(PASSWORD);
    });

    test("says to run again when an upgrade fails before anything new is started", () => {
      const { calls, installed, install } = start();
      installed(...ON);

      const { code, output } = install({ PULL_STATUS: "1" });

      expect(code).toBe(1);
      expect(output).toContain("Nothing new was started, so the data is as it was");
      expect(output).toContain(RESTORE);
      expect(output).not.toContain("Do not run this installer again");
      expect(calls()).not.toContain("compose up");
    });

    test("advises a reinstall when an upgrade without a backup fails", () => {
      const { installed, install } = start();
      installed(KEPT);

      const { code, output } = install({ UP_STATUS: "1" });

      expect(code).toBe(1);
      expect(output).toContain("choose reinstall (r)");
      expect(output).not.toContain("restore");
    });

    test("shows the password of an install that did not start", () => {
      const { value, install } = start();

      const { code, output } = install({ UP_STATUS: "1" });

      expect(code).toBe(1);
      expect(output).toContain("Ternakdata did not start");
      expect(output).toContain("\n  " + value("BACKUP_RECOVERY_PASSWORD") + "\n");
    });

    const settings: [string, boolean][] = [
      ["BACKUP_FOLDER=", false],
      ["BACKUP_FOLDER=''   # none", false],
      ["BACKUP_FOLDER=   # none", false],
      ["# BACKUP_FOLDER=/mnt/backups", false],
      ['BACKUP_FOLDER="/mnt/a disk" # external', true],
      ["export BACKUP_S3_ENDPOINT = https://s3.example.com", true],
    ];
    for (const [line, on] of settings) {
      test(`takes \`${line}\` in .env as backups ${on ? "on" : "off"}`, () => {
        const { calls, installed, install } = start();
        installed(KEPT, line);

        const { code, output } = install();

        expect({ code, output }).toMatchObject({ code: 0 });
        expect(calls().includes("compose run --rm -T backup now\n")).toBe(on);
      });
    }

    // As `curl ... | sh` runs it: what reads stdin would take the rest of the script.
    test.skipIf(shell !== "sh")("piped into the shell, goes on after the backup", () => {
      const { given, installed, install } = start();
      installed(...ON);

      const { code, output } = install({}, ["sh"], readFileSync(installSh, "utf8"));

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(given()).toStartWith("stdin=0 ");
      expect(output).toContain("Ternakdata is running");
    });

    // As `irm ... | iex` runs it, in the session of whoever types that.
    test.skipIf(shell === "sh")("through iex, ends no session and leaves it as it was", () => {
      const { installed, install } = start();
      installed(...ON);
      const session = [
        ...command.slice(0, -2),
        "-Command",
        `Get-Content -Raw '${installPs1.replaceAll("'", "''")}' | Invoke-Expression
         "left: $(Test-Path variable:end) $(Test-Path env:TERNAKDATA_IMAGE_TAG)"`,
      ];

      const { code, output } = install({}, session);

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(output).toContain("Ternakdata is running");
      expect(output).toEndWith("left: False False\n");
    });
  });
}
