// Runs scripts/restore.sh with a Docker that only says what a test wants and notes what it was
// asked: what the script refuses, and what it leaves then. `bun test scripts`. A restore with a
// real Docker is in restore.test.sh, and the steps in the backup image in backup/tests.
import { describe, expect, setDefaultTimeout, test } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";

setDefaultTimeout(60_000);

const PASSWORD = "the-recovery-password";

const DOCKER = `#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
case "$*" in
  "compose version --short") echo 2.40.3 ;;
  "image inspect --format "*) echo "TERNAKDATA_VERSION=$IMAGE_VERSION" ;;
  # What is not here is, once it was pulled.
  "image inspect $MISSING") grep -qx "pull $MISSING" "$CALLS" ;;
  "volume ls "*) [ -z "$VOLUMES" ] || echo "$VOLUMES" ;;
  *" restore list")
    [ "$RESTIC_PASSWORD" = "${PASSWORD}" ] || { echo "Error: another recovery password." >&2; exit 3; }
    echo "TIME                     VERSION      INSTALLATION  SIZE"
    echo "2026-12-24 11:00:00 UTC  sha-abc1234  0123abcd      1.0 GiB" ;;
  *" restore look "*)
    [ -z "$LOOK_ERROR" ] || { echo "Error: $LOOK_ERROR" >&2; exit 1; }
    printf 'id the-id\\ntime 2026-12-24 11:00:00 UTC\\nversion %s\\ntag %s\\n' "$VERSION" "$TAG"
    printf 'project ternakdata\\naddress 8000 127.0.0.1 CONTROL_PLANE_PORT CONTROL_PLANE_BIND\\n'
    case $VERSION in local*) echo "build Build them from commit abc1234" ;; esac ;;
  "run --rm -p 127.0.0.1:$TAKEN:1 "*)
    echo "docker: Error response from daemon: port is already allocated" >&2; exit 125 ;;
  create*) echo the-container ;;
  "cp the-container:/restored/. "*)
    printf "%s='of-the-backup'\n" BACKUP_FOLDER BACKUP_RECOVERY_PASSWORD > "$3/.env.restoring"
    echo "services: {}" > "$3/compose.yaml" ;;
  *" config --images") printf 'postgres:17\\nghcr.io/moez-rd/ternakdata/control-plane:%s\\n' "$TAG" ;;
  *" restore data "*)
    # Compose would take what is set here before .env.
    [ -z "\${BACKUP_FOLDER-}\${BACKUP_RECOVERY_PASSWORD-}" ] || { echo "Error: set in the shell" >&2; exit 1; }
    exit "$DATA_STATUS" ;;
  "compose config --services") printf 'postgres\\norchestrator\\ncontrol-plane\\n' ;;
  "compose up "*) exit "$UP_STATUS" ;;
  *" control_plane.restore_check") printf "$BROKEN"; exit "$CHECK_STATUS" ;;
esac
`;

describe.skipIf(!Bun.which("sh"))("restore.sh", () => {
  // An empty server beside a folder of backups, and what Docker says there.
  const server = (docker: Record<string, string> = {}) => {
    const home = mkdtempSync(join(tmpdir(), "restore-"));
    for (const folder of ["bin", "backups"]) mkdirSync(join(home, folder));
    writeFileSync(join(home, "bin", "docker"), DOCKER, { mode: 0o755 });
    writeFileSync(join(home, "calls"), "");
    return {
      dir: join(home, "ternakdata"),
      calls: () => readFileSync(join(home, "calls"), "utf8"),
      restore: (answers: Record<string, string> = {}) => {
        const result = Bun.spawnSync(["sh", join(import.meta.dir, "restore.sh")], {
          cwd: home,
          stdout: "pipe",
          stderr: "pipe",
          env: {
            ...process.env,
            PATH: join(home, "bin") + delimiter + process.env.PATH,
            CALLS: join(home, "calls"),
            VERSION: "sha-abc1234",
            IMAGE_VERSION: "sha-abc1234",
            TAG: "sha-abc1234",
            VOLUMES: "",
            LOOK_ERROR: "",
            TAKEN: "none",
            MISSING: "none",
            DATA_STATUS: "0",
            UP_STATUS: "0",
            BROKEN: "",
            CHECK_STATUS: "0",
            ...docker,
            TERNAKDATA_YES: "1",
            BACKUP_FOLDER: "backups",
            BACKUP_RECOVERY_PASSWORD: PASSWORD,
            ...answers,
          },
        });
        return { code: result.exitCode, output: result.stdout.toString() + result.stderr.toString() };
      },
    };
  };

  test("puts everything back, and starts it without the orchestrator", () => {
    const { dir, calls, restore } = server();

    const { code, output } = restore();

    expect({ code, output }).toMatchObject({ code: 0 });
    expect(readdirSync(dir).sort()).toEqual([".env", "compose.yaml"]);
    expect(output).toContain("Ternakdata is back as it was at 2026-12-24 11:00:00 UTC: http://127.0.0.1:8000/console/");
    expect(output).toContain("access that was taken\n     away since then is back");
    expect(output).toContain("Service account tokens (tdk_...) keep working");
    expect(output).toContain("docker compose up -d\n");
    expect(output).toEndWith("Every table and view has its files, and every volume can be listed.\n");
    // Its data is all there before anything but PostgreSQL starts, and .env comes last.
    const order = [
      " restore data the-id",
      " python -m control_plane.restore\n",
      "compose up -d postgres control-plane\n",
      "compose exec -T control-plane python -m control_plane.restore_check\n",
    ];
    const at = order.map((call) => calls().indexOf(call));
    expect(at).toEqual([...at].sort((a, b) => a - b));
    expect(at).not.toContain(-1);
    expect(calls() + output).not.toContain(PASSWORD);
  });

  test("names what is broken, and still ends well", () => {
    const orders = "project sales, table lab.shop_raw.orders: data file s3://a/b.parquet is missing";
    const daily = "project sales, view lab.mart.daily: metadata file s3://a/c.json is missing";
    const { restore } = server({ BROKEN: `${orders}\\n${daily}\\n` });

    const { code, output } = restore();

    expect({ code, output }).toMatchObject({ code: 0 });
    expect(output).toContain("Ternakdata is back as it was at");
    expect(output).toEndWith(`backup#broken-tables\n  ${orders}\n  ${daily}\n`);
  });

  test("ends well when the check fails, and says that nothing is known of the tables", () => {
    const { restore } = server({ CHECK_STATUS: "1" });

    const { code, output } = restore();

    expect({ code, output }).toMatchObject({ code: 0 });
    expect(output).toContain("Ternakdata is back as it was at");
    expect(output).toContain("Whether tables are broken is not known");
    expect(output).not.toContain("Every table and view has its files");
    expect(output).toEndWith("docker compose exec -T control-plane python -m control_plane.restore_check\n");
  });

  test("revokes the service account tokens only when asked", () => {
    const asked = server();

    const { output } = asked.restore({ TERNAKDATA_REVOKE_TOKENS: "1" });

    expect(asked.calls()).toContain("python -m control_plane.restore --revoke-tokens\n");
    expect(output).toContain("All service account tokens are revoked");
    const not = server();
    not.restore({ TERNAKDATA_REVOKE_TOKENS: "0" });
    expect(not.calls()).not.toContain("--revoke-tokens");
  });

  test("downloads only the images that are not here", () => {
    const { calls, restore } = server({ MISSING: "postgres:17" });

    const { code, output } = restore();

    expect({ code, output }).toMatchObject({ code: 0 });
    // The first is the program that reads the backups.
    expect(calls().match(/^.*pull .*$/gm)).toEqual([
      "pull --quiet ghcr.io/moez-rd/ternakdata/backup:latest",
      "pull postgres:17",
    ]);
  });

  test("takes the answers for this server into .env", () => {
    const { calls, restore } = server({ TAKEN: "8000" });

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
    ["no backup folder", {}, { BACKUP_FOLDER: "" }, "set BACKUP_FOLDER"],
    ["a backup folder that is not there", {}, { BACKUP_FOLDER: "gone" }, "There is no folder gone"],
    ["volumes that are there", { VOLUMES: "ternakdata_rustfs-data" }, {}, "could overwrite data: ternakdata_rustfs-data"],
    ["a backup that does not fit this server", { LOOK_ERROR: "another kind of processor" }, {}, "another kind of processor"],
    ["a port that is taken", { TAKEN: "8000" }, {}, "port is already allocated. Set another CONTROL_PLANE_PORT."],
  ];
  for (const [what, docker, answers, message] of refused) {
    test(`refuses ${what}, and changes nothing`, () => {
      const { dir, calls, restore } = server(docker);

      const { code, output } = restore(answers);

      expect(code).toBe(1);
      expect(output).toContain(message);
      expect(output).toEndWith("Nothing was changed.\n");
      expect(existsSync(dir)).toBe(false);
      expect(calls()).not.toMatch(/^(create|cp|compose (?!version))/m);
    });
  }

  test("refuses a folder that holds something, and leaves it", () => {
    const { dir, calls, restore } = server();
    mkdirSync(dir);
    writeFileSync(join(dir, "notes.txt"), "mine");

    const { code, output } = restore();

    expect(code).toBe(1);
    expect(output).toContain("ternakdata is not empty");
    expect(readdirSync(dir)).toEqual(["notes.txt"]);
    expect(calls()).not.toContain("restore");
  });

  test("says how to remove what a restore left that was killed", () => {
    const { dir, restore } = server();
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
      const { dir, calls, restore } = server({ DATA_STATUS: "1" });
      if (!made) mkdirSync(dir);

      const { code, output } = restore();

      expect(code).toBe(1);
      expect(output).toEndWith("This server is as it was before. Run the restore again when the cause is gone.\n");
      expect(calls()).toContain("--profile restore down -v --remove-orphans\n");
      expect(calls()).not.toContain("compose up");
      expect(existsSync(dir) ? readdirSync(dir) : null).toEqual(made ? null : []);
    });
  }

  test("keeps the data when only the start fails", () => {
    const { dir, calls, restore } = server({ UP_STATUS: "1" });

    const { code, output } = restore();

    expect(code).toBe(1);
    expect(output).toContain("All data is back, but Ternakdata did not start");
    expect(output).toContain("  docker compose up -d postgres control-plane");
    expect(readdirSync(dir).sort()).toEqual([".env", "compose.yaml"]);
    expect(calls()).not.toContain("down");
  });

  test("of images built locally, says which commit they need, and uses those that are there", () => {
    const local = { VERSION: "local-abc1234", TAG: "latest" };

    const without = server({ ...local, IMAGE_VERSION: "local-0000000" });
    const missing = without.restore();
    expect(missing.code).toBe(1);
    expect(missing.output).toContain("Build them from commit abc1234");
    expect(missing.output).toContain("but one of local-0000000");
    expect(existsSync(without.dir)).toBe(false);

    const there = server({ ...local, IMAGE_VERSION: "local-abc1234" });
    const found = there.restore();
    expect({ ...found }).toMatchObject({ code: 0 });
    expect(found.output).toContain("The images that were built on this server as local-abc1234 are used.");
    // Of the same tag, the registry has another version.
    for (const { calls } of [without, there]) {
      expect(calls()).not.toMatch(/pull ghcr\.io.*control-plane/);
    }
    expect(there.calls()).not.toContain("pull");
  });
});
