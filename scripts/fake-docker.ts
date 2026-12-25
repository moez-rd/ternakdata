// A Docker that only says what a test wants and notes what it was asked, for install.test.ts and
// restore.test.ts, which compile it: a program, as PowerShell starts it. What it says is in the
// environment.
import { appendFileSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const env = process.env as Record<string, string>;
const args = process.argv.slice(2);
const call = args.join(" ");
appendFileSync(env.CALLS, call + "\n");

// What a container was given from the environment: -e NAME.
args.forEach((arg, at) => {
  if (arg === "-e") appendFileSync(env.GIVEN, `${args[at + 1]}=${env[args[at + 1]] ?? ""}\n`);
});

const say = (text: string) => process.stdout.write(text + "\n");
const stop = (code: number, error: string): never => {
  process.stderr.write(error + "\n");
  process.exit(code);
};
const ends = (end: string) => call.endsWith(end);
const has = (part: string) => call.includes(part);

if (call === "compose version --short") say("2.40.3");
else if (call.startsWith("image inspect --format ")) say(`TERNAKDATA_VERSION=${env.IMAGE_VERSION}`);
else if (call === `image inspect ${env.MISSING}`) {
  // What is not here is, once it was pulled.
  if (!readFileSync(env.CALLS, "utf8").split("\n").includes(`pull ${env.MISSING}`)) process.exit(1);
} else if (call === "volume ls --quiet --filter label=ternakdata.environment") {
  if (env.ENVIRONMENTS) say(env.ENVIRONMENTS);
} else if (call.startsWith("volume ls ")) {
  if (env.VOLUMES) say(env.VOLUMES);
} else if (ends(" restore list")) {
  if (env.S3_ERROR) stop(1, `Error: ${env.S3_ERROR}`);
  if (env.RESTIC_PASSWORD !== env.PASSWORD) stop(3, "Error: another recovery password.");
  say("TIME                     VERSION      INSTALLATION  SIZE");
  say("2026-12-24 11:00:00 UTC  sha-abc1234  0123abcd      1.0 GiB");
} else if (has(" restore look ")) {
  if (env.LOOK_ERROR) stop(1, `Error: ${env.LOOK_ERROR}`);
  say(`id the-id\ntime 2026-12-24 11:00:00 UTC\nversion ${env.VERSION}\ntag ${env.TAG}`);
  say("project ternakdata\naddress 8000 127.0.0.1 CONTROL_PLANE_PORT CONTROL_PLANE_BIND");
  if (env.VERSION.startsWith("local")) say("build Build them from commit abc1234");
} else if (call.startsWith(`run --rm -p 127.0.0.1:${env.TAKEN}:1 `)) {
  stop(125, "docker: Error response from daemon: port is already allocated");
} else if (args[0] === "create") say("the-container");
else if (call.startsWith("cp the-container:/restored/. ")) {
  // As the program writes it: with where the backups are, and what opens them.
  const names = ["BACKUP_FOLDER", "BACKUP_S3_ENDPOINT", "BACKUP_S3_SECRET_KEY", "BACKUP_RECOVERY_PASSWORD"];
  writeFileSync(join(args[2], ".env.restoring"), names.map((name) => `${name}='of-the-backup'\n`).join(""));
  writeFileSync(join(args[2], "compose.yaml"), "services: {}\n");
} else if (ends(" config --images")) say(`postgres:17\nghcr.io/moez-rd/ternakdata/control-plane:${env.TAG}`);
else if (has(" restore data ")) {
  // Compose would take what is set here before .env.
  const set = ["BACKUP_FOLDER", "BACKUP_S3_ENDPOINT", "BACKUP_S3_SECRET_KEY", "BACKUP_RECOVERY_PASSWORD"];
  if (set.some((name) => env[name])) stop(1, "Error: set in the shell");
  process.exit(Number(env.DATA_STATUS));
} else if (call === "compose pull --policy missing") process.exit(Number(env.PULL_STATUS ?? 0));
else if (call === "compose config --services") say(env.SERVICES ?? "postgres\norchestrator\ncontrol-plane");
// What the installer asks before an upgrade.
else if (call === "compose ps --all --quiet backup") {
  if (env.CONTAINER) say(env.CONTAINER);
} else if (call.startsWith("inspect --format {{.Image}} ")) say("sha256:installed");
else if (call === "compose config --images backup") {
  say("postgres:17\nghcr.io/moez-rd/ternakdata/backup:latest");
} else if (call === "compose run --rm -T backup now") {
  // What it could read of a script that is piped into its shell, the tag it got, and the compose
  // file that was there.
  let read = "";
  try {
    read = readFileSync(0, "utf8");
  } catch {}
  const file = readFileSync("compose.yaml", "utf8").trim();
  appendFileSync(env.GIVEN, `stdin=${read.length} tag=${env.TERNAKDATA_IMAGE_TAG ?? ""} compose=${file}\n`);
  process.exit(Number(env.NOW_STATUS));
} else if (call === "compose run --rm -T backup list") {
  say("TIME                     VERSION      INSTALLATION  SIZE");
  say("2026-12-24 11:00:00 UTC  sha-abc1234  0123abcd      1.0 GiB");
}
else if (call.startsWith("compose up ")) {
  // Even an empty one would come before .env.
  const names = ["COMPOSE_FILE", "COMPOSE_PROJECT_NAME", "CONTROL_PLANE_PORT", "TERNAKDATA_IMAGE_TAG"];
  const set = names.filter((name) => name in env);
  if (set.length) stop(1, `Error: set in the shell: ${set.join(" ")}`);
  process.exit(Number(env.UP_STATUS));
}
else if (ends(" control_plane.restore_check")) {
  process.stdout.write(env.BROKEN ?? "");
  process.exit(Number(env.CHECK_STATUS));
}
