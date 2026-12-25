// Runs scripts/restore.sh and scripts/restore.ps1 with a Docker that only says what a test wants
// and notes what it was asked (fake-docker.ts): what a script refuses, and what it leaves then.
// Both pass the same tests. `bun test scripts`. A shell that is not installed is skipped. A
// restore with a real Docker is in restore.test.sh, and the steps in the backup image in
// backup/tests.
import { afterAll, beforeAll, describe, expect, setDefaultTimeout, test } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";

setDefaultTimeout(60_000);

const PASSWORD = "the-recovery-password";
const S3 = {
  BACKUP_FOLDER: "",
  BACKUP_S3_ENDPOINT: "https://s3.example.com/",
  BACKUP_S3_BUCKET: "my-backups",
  BACKUP_S3_FOLDER: "/ternakdata",
  BACKUP_S3_ACCESS_KEY: "the-access-key",
  BACKUP_S3_SECRET_KEY: "/the+secret/key",
};

// The fake Docker, a program on the PATH of every run.
const bin = mkdtempSync(join(tmpdir(), "restore-docker-"));
const homes: string[] = [];
beforeAll(() => {
  const built = Bun.spawnSync(
    [process.execPath, "build", "--compile", join(import.meta.dir, "fake-docker.ts"), "--outfile", join(bin, "docker")],
    { stderr: "pipe" },
  );
  if (built.exitCode !== 0) throw new Error(built.stderr.toString());
});
afterAll(() => {
  for (const dir of [bin, ...homes]) rmSync(dir, { recursive: true, force: true });
});

const restoreSh = join(import.meta.dir, "restore.sh");
const restorePs1 = join(import.meta.dir, "restore.ps1");
const shells: [string, string[]][] = [
  ["sh", ["sh", restoreSh]],
  ["pwsh", ["pwsh", "-NoProfile", "-File", restorePs1]],
  ["powershell", ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", restorePs1]],
];

// An empty server beside a folder of backups, and what Docker says there.
const server = (command: string[], docker: Record<string, string> = {}) => {
  // With a space in every path.
  const home = mkdtempSync(join(tmpdir(), "restore -"));
  homes.push(home);
  mkdirSync(join(home, "backups"));
  writeFileSync(join(home, "calls"), "");
  writeFileSync(join(home, "given"), "");
  const read = (file: string) => readFileSync(join(home, file), "utf8");
  return {
    home,
    dir: join(home, "ternakdata"),
    calls: () => read("calls"),
    given: () => read("given"),
    restore: (answers: Record<string, string> = {}, run: string[] = command) => {
      const result = Bun.spawnSync(run, {
        cwd: home,
        stdin: "ignore",
        stdout: "pipe",
        stderr: "pipe",
        env: {
          ...process.env,
          PATH: bin + delimiter + process.env.PATH,
          CALLS: join(home, "calls"),
          GIVEN: join(home, "given"),
          PASSWORD,
          VERSION: "sha-abc1234",
          IMAGE_VERSION: "sha-abc1234",
          TAG: "sha-abc1234",
          VOLUMES: "",
          ENVIRONMENTS: "",
          S3_ERROR: "",
          LOOK_ERROR: "",
          TAKEN: "none",
          MISSING: "none",
          DATA_STATUS: "0",
          UP_STATUS: "0",
          BROKEN: "",
          CHECK_STATUS: "0",
          BACKUP_S3_ENDPOINT: "",
          BACKUP_S3_BUCKET: "",
          BACKUP_S3_FOLDER: "",
          BACKUP_S3_ACCESS_KEY: "",
          BACKUP_S3_SECRET_KEY: "",
          ...docker,
          TERNAKDATA_YES: "1",
          BACKUP_FOLDER: "backups",
          BACKUP_RECOVERY_PASSWORD: PASSWORD,
          ...answers,
        },
      });
      const stdout = result.stdout.toString().replaceAll("\r\n", "\n");
      const stderr = result.stderr.toString().replaceAll("\r\n", "\n");
      // `end`: where the script itself says why it stopped.
      return { code: result.exitCode, output: stdout + stderr, end: command[0] === "sh" ? stderr : stdout };
    },
  };
};

for (const [shell, command] of shells) {
  describe.skipIf(!Bun.which(shell))(`restore, ${shell}`, () => {
    const start = (docker: Record<string, string> = {}) => server(command, docker);
    // What the script says to start the orchestrator, and to look for broken tables again.
    const then = shell === "sh" ? "&&" : ";";

    test("puts everything back, and starts it without the orchestrator", () => {
      const { dir, calls, given, restore } = start();

      const { code, output } = restore();

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(readdirSync(dir).sort()).toEqual([".env", "compose.yaml"]);
      expect(output).toContain("Ternakdata is back as it was at 2026-12-24 11:00:00 UTC: http://127.0.0.1:8000/console/");
      expect(output).toContain("access that was taken\n     away since then is back");
      expect(output).toContain("Service account tokens (tdk_...) keep working");
      expect(output).toContain(`${then} docker compose up -d\n`);
      expect(output).toEndWith("Every table and view has its files, and every volume can be listed.\n");
      // The program reads the folder, and its path in .env is one that Docker takes.
      expect(calls()).toMatch(/restore -\w+\/backups("?,target=\/destination,readonly|:\/destination:ro) /);
      expect(given()).toMatch(/^BACKUP_FOLDER=.*\/restore -\w+\/backups$/m);
      // Its data is all there before anything but PostgreSQL starts, and .env comes last.
      const order = [
        " restore data the-id",
        " python -m control_plane.restore\n",
        "compose up -d postgres control-plane\n",
        "compose up -d --wait control-plane lakekeeper spark-connect\n",
        "compose exec -T control-plane python -m control_plane.restore_check\n",
      ];
      const at = order.map((call) => calls().indexOf(call));
      expect(at).toEqual([...at].sort((a, b) => a - b));
      expect(at).not.toContain(-1);
      expect(calls() + output).not.toContain(PASSWORD);
    });

    test("restores from S3 storage, with the key in no argument and no message", () => {
      const { dir, calls, given, restore } = start();

      const { code, output } = restore(S3);

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(readdirSync(dir).sort()).toEqual([".env", "compose.yaml"]);
      expect(output).toContain("New backups go to https://s3.example.com/my-backups/ternakdata too");
      // Every step of the program, the one that writes .env too, gets the same.
      expect([...new Set(given().trimEnd().split("\n"))].sort()).toEqual(
        [
          `AWS_ACCESS_KEY_ID=${S3.BACKUP_S3_ACCESS_KEY}`,
          `AWS_SECRET_ACCESS_KEY=${S3.BACKUP_S3_SECRET_KEY}`,
          `BACKUP_S3_BUCKET=${S3.BACKUP_S3_BUCKET}`,
          `BACKUP_S3_ENDPOINT=${S3.BACKUP_S3_ENDPOINT}`,
          `BACKUP_S3_FOLDER=${S3.BACKUP_S3_FOLDER}`,
          `RESTIC_PASSWORD=${PASSWORD}`,
        ].sort(),
      );
      expect(calls()).not.toContain("/destination");
      for (const secret of [PASSWORD, S3.BACKUP_S3_ACCESS_KEY, S3.BACKUP_S3_SECRET_KEY]) {
        expect(calls() + output).not.toContain(secret);
      }
    });

    test("names what is broken, and still ends well", () => {
      const orders = "project sales, table lab.shop_raw.órdenes: data file s3://a/b.parquet is missing";
      const daily = "project sales, view lab.mart.daily: metadata file s3://a/c.json is missing";
      const { restore } = start({ BROKEN: `${orders}\n${daily}\n` });

      const { code, output } = restore();

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(output).toContain("Ternakdata is back as it was at");
      expect(output).toEndWith(`backup#broken-tables\n  ${orders}\n  ${daily}\n`);
    });

    test("ends well when the check fails, and says that nothing is known of the tables", () => {
      const { restore } = start({ CHECK_STATUS: "1" });

      const { code, output } = restore();

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(output).toContain("Ternakdata is back as it was at");
      expect(output).toContain("Whether tables are broken is not known");
      expect(output).not.toContain("Every table and view has its files");
      expect(output).toEndWith(`${then} docker compose exec -T control-plane python -m control_plane.restore_check\n`);
    });

    test("revokes the service account tokens only when asked", () => {
      const asked = start();

      const { output } = asked.restore({ TERNAKDATA_REVOKE_TOKENS: "1" });

      expect(asked.calls()).toContain("python -m control_plane.restore --revoke-tokens\n");
      expect(output).toContain("All service account tokens are revoked");
      const not = start();
      not.restore({ TERNAKDATA_REVOKE_TOKENS: "0" });
      expect(not.calls()).not.toContain("--revoke-tokens");
    });

    test("downloads only the images that are not here", () => {
      const { calls, restore } = start({ MISSING: "postgres:17" });

      const { code, output } = restore();

      expect({ code, output }).toMatchObject({ code: 0 });
      // The first is the program that reads the backups.
      expect(calls().match(/^pull .*$/gm)).toEqual([
        "pull --quiet ghcr.io/moez-rd/ternakdata/backup:latest",
        "pull postgres:17",
      ]);
    });

    test("takes the answers for this server into .env", () => {
      const { calls, restore } = start({ TAKEN: "8000" });

      const { code, output } = restore({ CONTROL_PLANE_PORT: "8001", COMPOSE_PROJECT_NAME: "lab" });

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(output).toContain("http://127.0.0.1:8001/console/");
      expect(calls()).toContain(
        "restore install the-id TERNAKDATA_IMAGE_TAG=sha-abc1234 COMPOSE_PROJECT_NAME=lab CONTROL_PLANE_PORT=8001\n",
      );
      expect(calls()).toContain("label=com.docker.compose.project=lab");
    });

    const refused: [string, Record<string, string>, Record<string, string>, string][] = [
      ["a wrong password", {}, { BACKUP_RECOVERY_PASSWORD: "a-typo" }, "Error: another recovery password."],
      ["no password", {}, { BACKUP_RECOVERY_PASSWORD: "" }, "set BACKUP_RECOVERY_PASSWORD"],
      ["no backup destination", {}, { BACKUP_FOLDER: "" }, "set BACKUP_FOLDER"],
      ["a backup folder that is not there", {}, { BACKUP_FOLDER: "gone" }, "There is no folder gone"],
      ["a folder and S3 storage at once", {}, { BACKUP_S3_BUCKET: "my-backups" }, "are both set"],
      ["S3 storage without its address", {}, { ...S3, BACKUP_S3_ENDPOINT: "" }, "set BACKUP_S3_ENDPOINT"],
      ["S3 storage without its secret key", {}, { ...S3, BACKUP_S3_SECRET_KEY: "" }, "set BACKUP_S3_SECRET_KEY"],
      ["S3 storage that cannot be used", { S3_ERROR: "no bucket my-backups" }, S3, "those settings are the answers above"],
      ["volumes that are there", { VOLUMES: "ternakdata_rustfs-data" }, {}, "could overwrite data: ternakdata_rustfs-data"],
      ["a backup that does not fit this server", { LOOK_ERROR: "another kind of processor" }, {}, "another kind of processor"],
      ["a port that is taken", { TAKEN: "8000" }, {}, "port is already allocated. Set another CONTROL_PLANE_PORT."],
    ];
    for (const [what, docker, answers, message] of refused) {
      test(`refuses ${what}, and changes nothing`, () => {
        const { dir, calls, restore } = start(docker);

        const { code, output, end } = restore(answers);

        expect(code).toBe(1);
        expect(output).toContain(message);
        expect(end).toEndWith("Nothing was changed.\n");
        expect(existsSync(dir)).toBe(false);
        expect(calls()).not.toMatch(/^(create|cp|compose (?!version))/m);
      });
    }

    test("restores beside environments, which removing a platform leaves", () => {
      const environments = "ternakdata_runs-environment-1a2b\nternakdata_runs-environment-3c4d";

      const { code, output } = start({ VOLUMES: environments, ENVIRONMENTS: environments }).restore();

      expect({ code, output }).toMatchObject({ code: 0 });
    });

    test("refuses a folder that holds something, and leaves it", () => {
      const { dir, calls, restore } = start();
      mkdirSync(dir);
      writeFileSync(join(dir, "notes.txt"), "mine");

      const { code, output } = restore();

      expect(code).toBe(1);
      expect(output).toContain("ternakdata is not empty");
      expect(readdirSync(dir)).toEqual(["notes.txt"]);
      expect(calls()).not.toContain("restore");
    });

    test("says how to remove what a restore left that was killed", () => {
      const { dir, restore } = start();
      mkdirSync(dir);
      writeFileSync(join(dir, ".env.restoring"), "A=1");

      const { code, output } = restore();

      expect(code).toBe(1);
      expect(output).toContain("stopped halfway");
      expect(output).toContain("docker compose --env-file .env.restoring --profile restore down -v");
      expect(readdirSync(dir)).toEqual([".env.restoring"]);
    });

    for (const made of [true, false]) {
      test(`removes what it made when it fails halfway, ${made ? "the folder too" : "but not the folder that was there"}`, () => {
        const { dir, calls, restore } = start({ DATA_STATUS: "1" });
        if (!made) mkdirSync(dir);

        const { code, end } = restore();

        expect(code).toBe(1);
        expect(end).toEndWith("This server is as it was before. Run the restore again when the cause is gone.\n");
        expect(calls()).toContain("--profile restore down -v --remove-orphans\n");
        expect(calls()).not.toContain("compose up");
        expect(existsSync(dir) ? readdirSync(dir) : null).toEqual(made ? null : []);
      });
    }

    test("keeps the data when only the start fails", () => {
      const { dir, calls, restore } = start({ UP_STATUS: "1" });

      const { code, output } = restore();

      expect(code).toBe(1);
      expect(output).toContain("All data is back, but Ternakdata did not start");
      expect(output).toContain("  docker compose up -d postgres control-plane");
      expect(readdirSync(dir).sort()).toEqual([".env", "compose.yaml"]);
      expect(calls()).not.toContain("down");
    });

    test("of images built locally, says which commit they need, and uses those that are there", () => {
      const local = { VERSION: "local-abc1234", TAG: "latest" };

      const without = start({ ...local, IMAGE_VERSION: "local-0000000" });
      const missing = without.restore();
      expect(missing.code).toBe(1);
      expect(missing.output).toContain("Build them from commit abc1234");
      expect(missing.output).toContain("but one of local-0000000");
      expect(existsSync(without.dir)).toBe(false);

      const there = start({ ...local, IMAGE_VERSION: "local-abc1234" });
      const found = there.restore();
      expect({ ...found }).toMatchObject({ code: 0 });
      expect(found.output).toContain("The images that were built on this server as local-abc1234 are used.");
      // Of the same tag, the registry has another version.
      for (const { calls } of [without, there]) {
        expect(calls()).not.toMatch(/pull ghcr\.io.*control-plane/);
      }
      expect(there.calls()).not.toContain("pull");
    });

    // As `irm ... | iex` runs it, in the session of whoever types that.
    test.skipIf(shell === "sh")("through iex, ends no session and leaves it as it was", () => {
      const { restore } = start();
      const session = [
        ...command.slice(0, -2),
        "-Command",
        // Windows PowerShell cannot make an empty variable, as some of the environment here are.
        `Get-ChildItem env: | Where-Object { -not $_.Value } | Remove-Item
         function Get-Environment { Get-ChildItem env: | ForEach-Object { "$($_.Name)=$($_.Value)" } | Sort-Object | Out-String }
         $before = Get-Environment
         $folder = "$PWD"
         foreach ($password in $env:BACKUP_RECOVERY_PASSWORD, 'a-typo') {
           $env:BACKUP_RECOVERY_PASSWORD = $password
           Get-Content -Raw '${restorePs1.replaceAll("'", "''")}' | Invoke-Expression
         }
         $env:BACKUP_RECOVERY_PASSWORD = '${PASSWORD}'
         "same folder: $($folder -eq "$PWD")"
         "same environment: $($before -eq (Get-Environment))"`,
      ];

      const { code, output } = restore({ TERNAKDATA_FOLDER: "ternakdata" }, session);

      expect({ code, output }).toMatchObject({ code: 0 });
      expect(output).toContain("Ternakdata is back as it was at");
      // The second time, the folder of the first is in the way.
      expect(output).toContain("is not empty");
      expect(output).toEndWith("same folder: True\nsame environment: True\n");
    });
  });
}
