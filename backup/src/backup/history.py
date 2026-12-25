"""The backup history: which backups and checks were made, are running or are asked for, and how
the service is. Two tables of the control plane (control-plane/src/control_plane/backups/), which
shows them and adds requests. The role `backup` reaches no other.

No backup depends on it. When PostgreSQL does not answer, or has no such tables yet, that is said
once, and the backup is made all the same."""

import json
import re
import threading
import time
import uuid
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from backup import backups, clock, postgres
from backup.backups import Backup
from backup.checks import ALL as ALL
from backup.output import say
from backup.settings import BackupError

BACKUP = "backup"
CHECK = "check"

# Who or what starts a backup or a check.
PERSON = "person"
SCHEDULE = "schedule"
COMMAND = "command"

# What a check reads: this or ALL.
STRUCTURE = "structure"

# Seconds between two signs of life, and until one that gives none counts as gone. The control
# plane lets the service itself be silent for 30.
BEAT = 10
LEASE = 60
# How long the end of a backup or a check is tried to be written, in seconds: PostgreSQL may be
# starting again.
PATIENCE = 30

# The control plane says the same of one whose lease ran out (backups/service.py).
KILLED = "It was killed before it was done, or the server went off."
STOPPED = "It was stopped before it was done."

LONGEST = 2000


class Unwritten(BackupError):
    """PostgreSQL did not take or give something of the history."""


class NoRequest(BackupError):
    """Nobody asks for this any more: another command did it meanwhile."""


@dataclass
class Item:
    """A backup or a check that runs."""

    id: str
    # Whether the history has it.
    written: bool
    size: int | None = None
    warnings: list[str] = field(default_factory=list)
    step: str | None = None
    # Set when the history should hear of it before the next sign of life.
    news: threading.Event = field(default_factory=threading.Event)

    def now(self, step: str) -> None:
        """What it does from now on. Another thread writes it, so nothing waits for PostgreSQL;
        of steps that follow each other faster, some are never written."""
        self.step = step
        self.news.set()


@dataclass(frozen=True)
class Request:
    kind: str
    # What a check reads.
    reads: str | None
    id: str


@dataclass(frozen=True)
class Look:
    """What the service must know of the history."""

    request: Request | None
    # The ids of those that run, or did when their program was killed.
    running: list[str]
    # When the last backup of this installation succeeded that is still there, or since when
    # backups go to this destination.
    good_since: datetime


class History:
    def __init__(self, hide: Callable[[str], str]) -> None:
        """`hide`: takes keys and passwords out of a text."""
        self._hide = hide
        self._said = ""

    # --- One backup or check ---

    @contextmanager
    def record(self, kind: str, cause: str, reads: str | None = None) -> Generator[Item]:
        """Notes how what is done inside begins and ends. Call it `alone`.

        Takes the request for the same when one waits, whatever starts it. With PERSON there must
        be one."""
        item = self._start(kind, cause, reads)
        try:
            with self._goes_on(item) if item.written else nullcontext():
                yield item
        # A stop too.
        except BaseException as error:
            stopped = not isinstance(error, Exception)
            # A backup counts once it is made, whatever comes after it.
            if item.size is None:
                reason = STOPPED if stopped else str(error) or type(error).__name__
                self._end(item, FAIL, stopped=stopped, error=reason)
            else:
                self._end(item, SUCCEED, stopped=stopped)
            raise
        self._end(item, SUCCEED)

    def made(self, item: Item, size: int) -> None:
        """The backup counts from now on."""
        item.size = size
        if item.written:
            self._tell(MADE, id=item.id, size=size)

    def _goes_on(self, item: Item) -> AbstractContextManager[None]:
        return self._keep(RENEW, lambda: {"id": item.id, "step": item.step}, item.news)

    def _start(self, kind: str, cause: str, reads: str | None) -> Item:
        id = str(uuid.uuid7())
        try:
            started = self._ask(
                START,
                id=id,
                kind=kind,
                reads=reads,
                cause=cause,
                installation=backups.installation(),
            )
        except Unwritten as error:
            self._complain(error)
            if cause == PERSON:
                raise
            return Item(id, written=False)
        if started["id"] is None:
            raise NoRequest("Nobody asks for it any more.")
        # Only one runs at a time, so the others are of programs that were killed.
        self.settle(started["others"])
        return Item(started["id"], written=True)

    def _end(self, item: Item, statement: str, *, stopped: bool = False, **values: str) -> None:
        if not item.written:
            return
        texts = {"warning": "\n".join(item.warnings) or None, **values}
        deadline = time.monotonic() + (0 if stopped else PATIENCE)
        while True:
            try:
                self._ask(statement, id=item.id, killed=False, **texts)
                return
            except Unwritten as error:
                # The service finds it later, as one that was killed.
                if time.monotonic() >= deadline:
                    self._complain(error)
                    return
            time.sleep(1)

    # --- All of them ---

    def match(self, found: Iterable[Backup], killed: Sequence[str] = ()) -> bool:
        """Brings the history in line with all backups that are at the destination. `killed`: the
        ids of items that no program runs any more, although the history says so. Whether it
        could."""
        rows = [
            {
                "id": backup.id,
                "time": backup.time.isoformat(),
                "size": backup.bytes,
                "installation": backup.installation,
            }
            for backup in found
        ]
        return self._tell(MATCH, found=rows, killed=list(killed)) is not None

    def settle(self, killed: Sequence[str]) -> None:
        """Ends the items of programs that were killed."""
        for id in killed:
            self._tell(SUCCEED, id=id, killed=True, warning=KILLED)
            self._tell(FAIL, id=id, killed=True, error=KILLED)

    # --- The service ---

    def look(self, state: dict[str, Any]) -> Look | None:
        """Says how the service is, and what the history asks of it. None: not known."""
        found = self._tell(LOOK, **state, installation=backups.installation())
        if found is None:
            return None
        request = found["request"]
        return Look(
            request and Request(**request),
            found["running"],
            datetime.fromisoformat(found["good_since"]),
        )

    def refuse(self, request: Request, reason: str) -> None:
        self._tell(REFUSE, id=request.id, error=reason)

    def present(self) -> AbstractContextManager[None]:
        """Says that the service is there, also while it is busy."""
        return self._keep(SEEN)

    # --- PostgreSQL ---

    @contextmanager
    def _keep(
        self,
        statement: str,
        values: Callable[[], dict[str, Any]] = dict,
        news: threading.Event | None = None,
    ) -> Generator[None]:
        """Runs a statement again and again meanwhile, and at once when there is `news`."""
        wake = news or threading.Event()
        done = threading.Event()

        def beat() -> None:
            while True:
                wake.wait(BEAT)
                if done.is_set():
                    return
                # Before the values are read: what is set after that is news again.
                wake.clear()
                self._tell(statement, **values())

        threading.Thread(target=beat, daemon=True).start()
        try:
            yield
        finally:
            done.set()
            wake.set()

    def _tell(self, statement: str, **values: Any) -> Any:
        """As `_ask`. None when that fails, which is said, but not again and again."""
        try:
            return self._ask(statement, **values)
        except Unwritten as error:
            self._complain(error)
            return None

    def _complain(self, error: Unwritten) -> None:
        message = self._hide(str(error))
        if message != self._said:
            say(f"The backup history is not up to date, but backups go on without it. {message}")
        self._said = message

    def _ask(self, statement: str, **values: Any) -> Any:
        """Runs a statement, in which $data is a JSON object of the values and of the time now.
        Gives the JSON that it answers, or an empty answer as {}."""
        for name in ("error", "warning", "settings_error"):
            if values.get(name):
                values[name] = self._safe(values[name])
        data = json.dumps(values | {"now": clock.now().isoformat()}).replace("'", "''")
        try:
            answer = postgres.query(statement.replace("$data", f"'{data}'::jsonb"))
        except (BackupError, OSError) as error:
            # Where in the statement says nothing, and would make the same trouble look new.
            message = re.sub(r"psql:<stdin>:\d+: | at character \d+", "", str(error))
            raise Unwritten(message) from error
        if self._said:
            say("The backup history can be written again.")
        self._said = ""
        return json.loads(answer or "{}")

    def _safe(self, text: str) -> str:
        """Fit to be shown to platform admins, and to be stored."""
        # As in https://name:password@storage.
        text = re.sub(r"(\w://)[^/\s]+@", r"\1***@", self._hide(text)).replace("\0", "")
        return text if len(text) <= LONGEST else f"{text[:LONGEST]}…"


# Takes the request that waits, or adds an item. Nobody else starts one meanwhile.
START = f"""
WITH taken AS (
    UPDATE backup_history
    SET status = 'running', started_at = ($data->>'now')::timestamptz,
        installation = $data->>'installation',
        lease_expires_at = now() + interval '{LEASE} seconds'
    WHERE status = 'queued' AND kind = $data->>'kind'
        AND reads IS NOT DISTINCT FROM $data->>'reads'
    RETURNING id
), added AS (
    INSERT INTO backup_history
        (id, kind, reads, status, cause, created_at, started_at, installation, lease_expires_at)
    SELECT ($data->>'id')::uuid, $data->>'kind', $data->>'reads', 'running', $data->>'cause',
        ($data->>'now')::timestamptz, ($data->>'now')::timestamptz, $data->>'installation',
        now() + interval '{LEASE} seconds'
    WHERE $data->>'cause' <> 'person' AND NOT EXISTS (SELECT FROM taken)
    RETURNING id
)
SELECT json_build_object(
    'id', (SELECT id FROM taken UNION ALL SELECT id FROM added),
    -- As they were before this statement.
    'others', (SELECT coalesce(json_agg(id), '[]') FROM backup_history WHERE status = 'running')
)
"""

RENEW = f"""
UPDATE backup_history
SET lease_expires_at = now() + interval '{LEASE} seconds', step = $data->>'step'
WHERE id = ($data->>'id')::uuid AND status = 'running'
"""

MADE = """
UPDATE backup_history SET size = ($data->>'size')::bigint WHERE id = ($data->>'id')::uuid
"""

# When it ended: of one that was killed, about when it was seen last.
ENDED = """
CASE WHEN ($data->>'killed')::boolean THEN least(lease_expires_at, ($data->>'now')::timestamptz)
    ELSE ($data->>'now')::timestamptz END
"""

# One that was killed succeeded if its backup was made.
SUCCEED = f"""
UPDATE backup_history
SET status = 'succeeded', finished_at = {ENDED}, warning = $data->>'warning', step = NULL,
    lease_expires_at = NULL
WHERE id = ($data->>'id')::uuid AND status = 'running'
    AND (NOT ($data->>'killed')::boolean OR size IS NOT NULL)
"""

# Tries of the schedule that fail one after another become one item, the first: a destination
# that is gone for a week would fill the history otherwise.
FAIL = f"""
WITH this AS (
    SELECT * FROM backup_history WHERE id = ($data->>'id')::uuid AND status = 'running'
), before AS (
    SELECT was.* FROM backup_history AS was, this
    WHERE was.kind = 'backup' AND this.kind = 'backup' AND was.id <> this.id
        AND was.installation = this.installation AND was.status IN ('succeeded', 'failed')
        AND was.created_at <= this.created_at
    ORDER BY was.created_at DESC, was.id DESC LIMIT 1
), first AS (
    UPDATE backup_history AS first
    SET tries = first.tries + 1, last_try_at = this.started_at, error = $data->>'error'
    FROM before, this
    WHERE first.id = before.id AND before.status = 'failed'
        AND before.cause = 'schedule' AND this.cause = 'schedule'
    RETURNING first.id
), merged AS (
    DELETE FROM backup_history USING this
    WHERE backup_history.id = this.id AND EXISTS (SELECT FROM first)
)
UPDATE backup_history
SET status = 'failed', finished_at = {ENDED}, error = $data->>'error', step = NULL,
    lease_expires_at = NULL
WHERE id = (SELECT id FROM this) AND NOT EXISTS (SELECT FROM first)
"""

# One that runs is left alone. Of one that is only known from the destination, the moment that its
# data is from is all that is known.
MATCH = """
WITH found AS (
    SELECT * FROM jsonb_to_recordset($data->'found')
        AS found (id uuid, "time" timestamptz, size bigint, installation text)
), gone AS (
    UPDATE backup_history SET removed = true
    WHERE kind = 'backup' AND status = 'succeeded' AND NOT removed
        AND id NOT IN (SELECT id FROM found)
)
INSERT INTO backup_history AS item
    (id, kind, status, created_at, started_at, finished_at, size, installation)
SELECT id, 'backup', 'succeeded', "time", "time", "time", size, installation FROM found
ON CONFLICT (id) DO UPDATE
SET status = 'succeeded', finished_at = coalesce(item.finished_at, excluded.finished_at),
    size = excluded.size, error = NULL, step = NULL, removed = false, lease_expires_at = NULL
WHERE item.removed OR item.status = 'failed'
    OR (item.status = 'running' AND $data->'killed' ? item.id::text)
"""

SAME = """
(was.installation, was.is_off, was.destination)
    IS NOT DISTINCT FROM (excluded.installation, excluded.is_off, excluded.destination)
"""

# With settings that are wrong, and right after a start, when backups are late stays as it was
# reckoned before.
LOOK = f"""
WITH said AS (
    SELECT * FROM jsonb_populate_record(NULL::backup_service, $data)
), service AS (
    INSERT INTO backup_service AS was
        (id, seen_at, since, installation, is_off, settings_error, destination, schedule,
        timezone, keep_daily, keep_weekly, next_at, late_at, last_check, damage)
    SELECT 1, now(), ($data->>'now')::timestamptz, installation, is_off, settings_error,
        destination, schedule, timezone, keep_daily, keep_weekly, next_at, late_at, last_check,
        damage
    FROM said
    ON CONFLICT (id) DO UPDATE
    SET seen_at = excluded.seen_at, installation = excluded.installation,
        is_off = excluded.is_off, settings_error = excluded.settings_error,
        destination = excluded.destination, schedule = excluded.schedule,
        timezone = excluded.timezone, keep_daily = excluded.keep_daily,
        keep_weekly = excluded.keep_weekly, next_at = excluded.next_at,
        last_check = excluded.last_check, damage = excluded.damage,
        since = CASE WHEN {SAME} THEN was.since ELSE excluded.since END,
        late_at = CASE WHEN excluded.settings_error IS NOT NULL OR {SAME}
            THEN coalesce(excluded.late_at, was.late_at) ELSE excluded.late_at END
    RETURNING since, installation
)
SELECT json_build_object(
    'request', (
        SELECT json_build_object('kind', kind, 'reads', reads, 'id', id)
        FROM backup_history WHERE status = 'queued' ORDER BY created_at LIMIT 1
    ),
    'running', (SELECT coalesce(json_agg(id), '[]') FROM backup_history WHERE status = 'running'),
    'good_since', coalesce((
        SELECT max(finished_at) FROM backup_history
        WHERE kind = 'backup' AND status = 'succeeded' AND NOT removed
            AND installation = service.installation
    ), since)
)
FROM service
"""

REFUSE = """
UPDATE backup_history
SET status = 'failed', finished_at = ($data->>'now')::timestamptz, error = $data->>'error'
WHERE id = ($data->>'id')::uuid AND status = 'queued'
"""

SEEN = "UPDATE backup_service SET seen_at = now()"
