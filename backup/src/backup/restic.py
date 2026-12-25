"""Runs restic, which encrypts, stores and finds what a backup holds.

Its repository is the destination: each `backup` adds a snapshot to it, and stores only the
data that no earlier snapshot has."""

import json
import os
import re
import subprocess
import threading
from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic, sleep

from backup.output import say, size
from backup.settings import DOCS, WORK, BackupError

# restic's exit codes (https://restic.readthedocs.io/en/v0.20.0/075_scripting.html#exit-codes).
SOME_FILES_NOT_READ = 3
NO_REPOSITORY = 10
LOCKED = 11
WRONG_PASSWORD = 12

# How a check of restic ends that found something wrong.
DAMAGE_FOUND = "repository contains errors"

# restic takes the last snapshot of the same host and folder as the one to compare with, but
# every container has a name of its own.
HOST = "ternakdata"


@dataclass(frozen=True)
class Patience:
    """How long restic may wait for a destination that fails. Both in seconds."""

    # For one request on which nothing moves, before it is sent again.
    request: int
    # From the first failure on, while requests are sent again.
    failing: int


# A question is asked while someone waits. A backup or a restore survives a short loss of the
# connection.
QUESTION = Patience(request=30, failing=30)
TRANSFER = Patience(request=120, failing=300)

# restic locks the repository itself: while one stores, none removes, and while one removes, none
# does either, whichever installation it is of. A check keeps both out. How long to wait for
# another, in seconds: a backup must be made, while what is old can also go after the next one,
# and a check can wait too.
WAIT_TO_STORE = 3600
WAIT_TO_REMOVE = 600
# How often to look meanwhile.
LOOK_AGAIN = 10

# What restic says of a request that it sends again, and then of how that ended.
REQUEST = re.compile(
    r"(?P<request>\w+\(.*?\)) "
    r"(?:(?P<again>returned error, retrying after [^:]+: )|operation successful after|failed: )"
)


class ResticError(BackupError):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class DestinationLost(ResticError):
    """The destination failed for longer than a command waits."""


@dataclass(frozen=True)
class Stored:
    # All that was read, and what of it was new and sent, compressed.
    bytes: int
    sent: int


@dataclass(frozen=True)
class Snapshot:
    id: str
    time: datetime
    tags: list[str]
    bytes: int


@dataclass(frozen=True)
class Restic:
    repository: str
    # Of S3 storage only.
    region: str = ""

    def exists(self) -> bool:
        """Whether there is a repository. A wrong password is a ResticError."""
        try:
            self._run("cat", "config", "--no-lock")
        except ResticError as error:
            if error.code == NO_REPOSITORY:
                return False
            raise
        return True

    def init(self) -> None:
        self._run("init")

    def snapshots(self) -> list[Snapshot]:
        found = json.loads(self._run("snapshots", "--no-lock"))
        return [
            Snapshot(
                id=snapshot["id"],
                time=datetime.fromisoformat(snapshot["time"]),
                tags=snapshot.get("tags") or [],
                bytes=snapshot.get("summary", {}).get("total_bytes_processed", 0),
            )
            for snapshot in found
        ]

    def backup(
        self,
        targets: Sequence[str],
        *,
        folder: Path,
        tags: Sequence[str],
        time: datetime | None = None,
        exclude: Path | None = None,
        in_use: bool = False,
    ) -> Stored:
        """Stores files and folders, named from `folder`, as one snapshot.

        `in_use`: other programs change the files meanwhile, so some may be gone by the time
        restic reads them. Any other file that cannot be read is an error."""
        command = ["backup", *targets, "--host", HOST]
        for tag in tags:
            command += ["--tag", tag]
        if time is not None:
            command += ["--time", time.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")]
        if exclude is not None:
            command += ["--exclude", str(exclude)]

        return self._when_free(lambda: self._backup(command, folder, in_use), WAIT_TO_STORE)

    def _backup(self, command: Sequence[str], folder: Path, in_use: bool) -> Stored:
        summary = None
        with self._start(command, TRANSFER, folder) as running:
            for message in _messages(running.output):
                if message["message_type"] == "status":
                    _say_progress(message, "bytes_done")
                elif message["message_type"] == "summary":
                    summary = message
            code, errors = running.finish()

        if code == SOME_FILES_NOT_READ:
            _check_unread(errors, in_use=in_use)
        elif code != 0:
            raise ResticError(code, _reason(errors))
        if summary is None:
            raise ResticError(code, "restic did not say what it stored")
        return Stored(bytes=summary["total_bytes_processed"], sent=summary["data_added_packed"])

    def remove(self, snapshots: Sequence[str]) -> int:
        """Removes snapshots, and all data that none of the others needs, also what a killed
        restic left. Gives how many bytes that freed."""
        command = ["forget", *snapshots, "--prune"] if snapshots else ["prune"]
        output = self._when_free(lambda: self._run(*command, patience=TRANSFER), WAIT_TO_REMOVE)
        return sum(
            message["bytes"]["remove_total"]
            for message in _messages(output.splitlines())
            if message["message_type"] == "summary"
        )

    def restore(self, snapshot: str, target: Path) -> None:
        """Puts all of a snapshot into a folder, with owners and rights. Leaves files that are
        there already, unless they differ in size or time: then the snapshot's replace them."""
        command = ["restore", snapshot, "--no-lock", "--target", str(target)]
        with self._start([*command, "--overwrite", "if-changed"], TRANSFER) as running:
            for message in _messages(running.output):
                if message["message_type"] == "status":
                    _say_progress(message, "bytes_restored")
            code, errors = running.finish()
        if code != 0:
            raise ResticError(code, _reason(errors))

    def check(self, read: str = "", *, lock: bool = True) -> str:
        """Checks that every file that snapshots need is there, in its size, and with `read`,
        "3/7" for a part or "all", that its content is whole. Reads from the destination, not the
        cache. Gives the first damage, or "" for none. Raises when it cannot check.

        `lock`: keeps others from storing and removing meanwhile."""
        command = ["check"]
        if read:
            command.append("--read-data" if read == "all" else f"--read-data-subset={read}")
        if not lock:
            command.append("--no-lock")

        def act() -> str:
            with self._start(command, TRANSFER) as running:
                running.output.read()
                code, errors = running.finish()
            if code == 0:
                return ""
            # Else it could not check, such as a locked repository or without a connection. Its
            # summary counts an error then too.
            if _reason(errors) != DAMAGE_FOUND:
                raise ResticError(code, _reason(errors))
            return _first_error(errors)

        return self._when_free(act, WAIT_TO_REMOVE)

    def _when_free[T](self, act: Callable[[], T], wait: int) -> T:
        """Does it once no other restic has a lock in the way."""
        started = monotonic()
        waiting = False
        while True:
            try:
                return act()
            except ResticError as error:
                if error.code != LOCKED:
                    raise
                if monotonic() - started > wait:
                    raise ResticError(
                        LOCKED,
                        f"The backup destination was in use for {wait // 60} minutes, by another "
                        "installation or by a backup that was killed.",
                    ) from error
            # Removes only the locks of a restic that was killed, which it knows by their age of
            # half an hour: one that runs renews its own.
            self._run("unlock")
            if waiting:
                sleep(LOOK_AGAIN)
            else:
                say(
                    "Waiting for the backup destination: another installation uses it, or a "
                    "backup was killed less than half an hour ago"
                )
                waiting = True

    def _run(self, *command: str, patience: Patience | None = None) -> str:
        with self._start(command, patience or QUESTION) as running:
            output = running.output.read()
            code, errors = running.finish()
        if code != 0:
            raise ResticError(code, _reason(errors))
        return output

    @contextmanager
    def _start(
        self, command: Sequence[str], patience: Patience, folder: Path | None = None
    ) -> Generator[_Running]:
        options = ["--stuck-request-timeout", f"{patience.request}s"]
        if self.region:
            # Else the S3 client tries each request ten times before restic says that it fails.
            options += ["-o", "s3.retries=1"]
        with subprocess.Popen(
            ["restic", "--json", *options, *command],
            env=self._environment(),
            cwd=folder,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
        ) as process:
            running = _Running(process, patience)
            try:
                yield running
            except BaseException:
                running.stop()
                raise

    def _environment(self) -> dict[str, str]:
        return os.environ | {
            "RESTIC_REPOSITORY": self.repository,
            "RESTIC_CACHE_DIR": str(WORK / "cache"),
            # How often it says how far a backup or a restore is: every ten seconds.
            "RESTIC_PROGRESS_FPS": "0.1",
            # --time is in the local time zone.
            "TZ": "UTC",
            "AWS_DEFAULT_REGION": self.region,
        }


class _Running:
    """A restic that runs. Ends it when the destination has failed for too long: restic itself
    sends a request again for 15 minutes, whatever the failure, and has no setting for it."""

    def __init__(self, process: subprocess.Popen[str], patience: Patience) -> None:
        assert process.stdout is not None
        self.output = process.stdout
        self._process = process
        self._patience = patience
        self._errors: list[str] = []
        # The requests that failed last time, and why the latest of them did.
        self._failing: set[str] = set()
        self._failure = ""
        self._timer: threading.Timer | None = None
        self._gave_up = False
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def finish(self) -> tuple[int, str]:
        """restic's exit code, and what it said of errors."""
        code = self._process.wait()
        self._reader.join()
        if self._gave_up and code != 0:
            raise DestinationLost(
                code,
                "The connection to the backup destination was lost, or the destination failed, "
                f"for {self._patience.failing} seconds. The last error: {self._failure}.",
            )
        return code, "".join(self._errors)

    def stop(self) -> None:
        _end(self._process)
        self._reader.join()

    def _read(self) -> None:
        assert self._process.stderr is not None
        for line in self._process.stderr:
            match = REQUEST.match(line)
            if match is None:
                self._errors.append(line)
            elif match["again"]:
                self._failing.add(match["request"])
                self._failure = line[match.end() :].strip()
                if self._timer is None:
                    self._timer = threading.Timer(self._patience.failing, self._give_up)
                    self._timer.daemon = True
                    self._timer.start()
            else:
                self._failing.discard(match["request"])
                if not self._failing:
                    self._stop_timer()
        self._stop_timer()

    def _stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _give_up(self) -> None:
        self._gave_up = True
        _end(self._process)


def _end(process: subprocess.Popen[str]) -> None:
    """Lets restic remove its lock from the repository, but not for long: without a connection
    it cannot."""
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()


def _messages(lines: Iterable[str]) -> Iterator[dict]:
    """restic's messages, one JSON object a line. Skips lines that are none."""
    for line in lines:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and "message_type" in message:
            yield message


def _say_progress(status: dict, done: str) -> None:
    if status.get("total_bytes"):
        say(f"  {size(status.get(done, 0))} of {size(status['total_bytes'])}")


def _first_error(errors: str) -> str:
    """The first thing that a check found: what follows says how to repair it with restic."""
    found = [
        message["message"]
        for message in _messages(errors.splitlines())
        if message["message_type"] == "error"
    ]
    first = found[0].strip().splitlines()[0] if found else _reason(errors)
    return first if len(first) <= 200 else f"{first[:200]}…"


def _reason(errors: str) -> str:
    """Why restic stopped: its last message, or all it wrote when that is none of its own."""
    reasons = [
        message["message"]
        for message in _messages(errors.splitlines())
        if message["message_type"] == "exit_error"
    ]
    reason = (reasons[-1] if reasons else errors).strip().removeprefix("Fatal: ")
    if "access denied" in reason.lower():
        return (
            f"The key may not read or store files there. Give it the rights in {DOCS}. ({reason})"
        )
    return reason


def _check_unread(errors: str, *, in_use: bool) -> None:
    """Raises unless every file that restic could not read is one that is gone."""
    unread = [
        message
        for message in _messages(errors.splitlines())
        # Errors of the scan, which only counts, come back when the file is read.
        if message["message_type"] == "error" and message["during"] == "archival"
    ]
    real = [
        message
        for message in unread
        if not (in_use and "no such file or directory" in message["error"]["message"])
    ]
    if unread and not real:
        return
    if not real:
        raise ResticError(SOME_FILES_NOT_READ, _reason(errors))
    first = f"{real[0]['item']} ({real[0]['error']['message']})"
    others = f" and {len(real) - 1} more" if len(real) > 1 else ""
    raise ResticError(SOME_FILES_NOT_READ, f"Could not read {first}{others}")
