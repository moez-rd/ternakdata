import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from python_runner.main import run
from python_runner.offline import StillOnline
from python_runner.spec import RunSpec

GIT_TOKEN = "git-t0ken"


def run_cli(spec: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "python_runner"],
        input=json.dumps(spec),
        env=os.environ,
        capture_output=True,
        text=True,
        timeout=120,
    )


def with_main(spec: dict[str, Any], code: str, **files: str) -> dict[str, Any]:
    """The spec, with code as its main file and `files` beside it."""
    spec["code"]["files"] = {"jobs/daily.py": code} | {
        f"jobs/{name}.py": text for name, text in files.items()
    }
    return spec


def test_an_invalid_spec_exits_with_2_and_says_where(spec: dict[str, Any]) -> None:
    spec["main"] = "jobs/daily.sql"

    done = run_cli(spec)

    assert done.returncode == 2
    assert json.loads(done.stdout) == {
        "status": "failed",
        "result": None,
        "error": "Invalid run spec: main",
    }


def test_the_code_gets_the_parameters_typed_and_prints_to_the_log(
    spec: dict[str, Any],
) -> None:
    code = (
        "from ternakdata import parameters\n"
        "print({name: type(value).__name__ for name, value in parameters.items()})\n"
        "print(parameters['day'].isoformat(), parameters['limit'] * 2)\n"
    )

    done = run_cli(with_main(spec, code))

    assert done.returncode == 0, done.stderr
    # stdout holds the result line only; what the code prints is in the log.
    assert [json.loads(line) for line in done.stdout.splitlines()] == [
        {"status": "succeeded", "result": {"commit": None}, "error": None}
    ]
    types = "{'day': 'date', 'limit': 'int', 'ratio': 'float', 'dry_run': 'bool', 'label': 'str'}"
    assert types in done.stderr
    assert "2026-12-19 14" in done.stderr


def test_the_main_file_runs_as_python_runs_it(spec: dict[str, Any]) -> None:
    code = (
        "import os, sys\n"
        "import helpers\n"
        "assert __name__ == '__main__'\n"
        "assert sys.argv[0].endswith('daily.py')\n"
        "assert sys.path[0].endswith('jobs'), sys.path\n"
        "print('cwd', sorted(os.listdir('.')))\n"
        "print(helpers.double(21))\n"
    )

    done = run_cli(with_main(spec, code, helpers="def double(x):\n    return 2 * x\n"))

    assert done.returncode == 0, done.stderr
    assert "cwd ['jobs']" in done.stderr
    assert "42" in done.stderr


@pytest.mark.parametrize(
    ("message", "says"),
    [
        # A table that is there: only the Spark task that writes its files is refused.
        (
            "Job aborted: java.io.UncheckedIOException: Failed to close current writer\n"
            "\tat org.apache.iceberg.io.RollingFileWriter.closeCurrentWriter\n"
            "Caused by: java.io.IOException: org.apache.iceberg.exceptions.ForbiddenException: "
            "Forbidden: Table action `can_write_data` forbidden on table 'ops.pay' in warehouse "
            "`01a2`\n\t... 21 more",
            "The run's service account has no write access to table 'ops.pay' in warehouse `01a2`",
        ),
        (
            "(org.apache.iceberg.exceptions.ForbiddenException) Forbidden: Namespace action "
            "`can_create_table` forbidden on namespace with name 'ops' in warehouse `01a2`",
            "(org.apache.iceberg.exceptions.ForbiddenException) The run's service account has no "
            "write access to namespace with name 'ops' in warehouse `01a2`",
        ),
        (
            "Forbidden: Warehouse action `can_create_namespace` forbidden on warehouse `01a2`",
            "The run's service account has no write access to warehouse `01a2`",
        ),
        (
            "Forbidden: Table action `can_read_data` forbidden on table 'ops.pay' in warehouse "
            "`01a2`",
            "The run's service account has no read access to table 'ops.pay' in warehouse `01a2`",
        ),
    ],
)
def test_a_refused_access_names_the_grant_and_the_object(
    spec: dict[str, Any], message: str, says: str
) -> None:
    done = run_cli(with_main(spec, f"raise ValueError({message!r})\n"))

    assert json.loads(done.stdout)["error"] == f"daily.py failed: ValueError: {says}"


def test_a_table_that_is_not_found_may_be_one_without_access(spec: dict[str, Any]) -> None:
    code = (
        "raise ValueError('[TABLE_OR_VIEW_NOT_FOUND] The table or view `lab`.`ops`.`pay` cannot "
        "be found. Verify the spelling.')\n"
    )

    done = run_cli(with_main(spec, code))

    assert json.loads(done.stdout)["error"] == (
        "daily.py failed: ValueError: [TABLE_OR_VIEW_NOT_FOUND] The table or view "
        "`lab`.`ops`.`pay` not found, or the run's service account has no access. Verify the "
        "spelling."
    )


def test_a_failing_main_file_fails_the_run_with_its_error(spec: dict[str, Any]) -> None:
    code = "def check():\n    raise ValueError('no orders on 2026-12-19\\nmore')\ncheck()\n"

    done = run_cli(with_main(spec, code))

    assert done.returncode == 1
    result = json.loads(done.stdout)
    assert result["error"] == "daily.py failed: ValueError: no orders on 2026-12-19"
    assert "Traceback" in done.stderr and "in check" in done.stderr


@pytest.mark.parametrize(
    ("code", "error", "exit_code"),
    [
        ("import sys\nsys.exit(0)\n", None, 0),
        ("import sys\nsys.exit()\n", None, 0),
        ("import sys\nsys.exit(3)\n", "daily.py exited with code 3", 1),
        ("import sys\nsys.exit('no data')\n", "daily.py exited: no data", 1),
    ],
)
def test_sys_exit_ends_the_run_as_its_code_says(
    spec: dict[str, Any], code: str, error: str | None, exit_code: int
) -> None:
    done = run_cli(with_main(spec, code))

    assert done.returncode == exit_code
    assert json.loads(done.stdout)["error"] == error


def test_the_code_never_sees_the_git_token(
    spec: dict[str, Any], repository: Path, tmp_path: Path
) -> None:
    seen = tmp_path / "seen.txt"
    (repository / "jobs" / "daily.py").write_text(
        "import os, pathlib\n"
        "context = pathlib.Path(os.environ['TERNAKDATA_RUN_CONTEXT']).read_text()\n"
        f"pathlib.Path({str(seen)!r}).write_text(context + repr(dict(os.environ)))\n",
        encoding="utf-8",
    )
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qam", "x"],
        cwd=repository,
        check=True,
    )
    spec["code"] = {"kind": "git", "url": repository.as_uri(), "token": GIT_TOKEN}

    done = run_cli(spec)

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["result"]["commit"]
    context = seen.read_text(encoding="utf-8")
    assert '"catalogs"' in context and '"parameters"' in context
    assert GIT_TOKEN not in context
    assert '"code"' not in context


def test_a_missing_main_file_says_so(spec: dict[str, Any]) -> None:
    spec["main"] = "jobs/weekly.py"

    result = run(RunSpec.model_validate(spec))

    assert (result.status, result.error) == ("failed", "There is no jobs/weekly.py in the code")


def test_a_run_left_online_runs_none_of_its_code(spec: dict[str, Any], tmp_path: Path) -> None:
    ran = tmp_path / "ran"
    with_main(spec, f"open({str(ran)!r}, 'w').close()\n")

    def left_online() -> None:
        raise StillOnline("The run was not taken off the internet within 60 seconds")

    result = run(RunSpec.model_validate(spec), left_online)

    assert result.status == "failed"
    assert result.error == "The run was not taken off the internet within 60 seconds"
    assert not ran.exists()


def test_errors_hold_no_token(spec: dict[str, Any]) -> None:
    token = spec["auth"]["token"]
    code = (
        "import json, os\nraise RuntimeError(open(os.environ['TERNAKDATA_RUN_CONTEXT']).read())\n"
    )
    with_main(spec, code)

    result = run(RunSpec.model_validate(spec))

    assert result.status == "failed"
    assert result.error is not None
    assert token not in result.error


def test_unknown_arguments_exit_with_2(spec: dict[str, Any]) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "python_runner", "--offline"],
        input=json.dumps(spec),
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert done.returncode == 2
    assert "usage: python-runner" in done.stderr
