"""Execution of a script: its runner spec."""

from collections.abc import Mapping
from typing import Any

from control_plane.errors import InvalidRequestError
from control_plane.scripts.models import Script
from control_plane.targets.code import code_secret_of
from control_plane.targets.execution import Internet, RunCannotStart, RunContext, RunnerSpec
from control_plane.versions.service import no_version, published_code


class ScriptExecutor:
    def validate_parameters(self, target: Script, parameters: Mapping[str, Any]) -> dict[str, Any]:
        """Its own job keeps its parameters, and is the only one to run it."""
        raise InvalidRequestError(f"{target.label} has a script that no other job can run")

    async def build_spec(self, target: Script, context: RunContext) -> RunnerSpec:
        """Records on the run the version it runs, for published code, and the file: commit after.

        No grant is checked: what the code reads and writes is only known while it runs, and it
        may do no more with its default than read it."""
        if target.catalog is not None:
            context.require_active(target.catalog)
        run = context.run
        secret = code_secret_of(target, context.secret_box)
        code = target.code_source()
        published = None
        if code.published:
            published = await published_code(context.session, target, run)
            if published is None:
                raise RunCannotStart(no_version(target))
        # The version's, not the settings': they may name another since it was published. Asked
        # again for the spec, code from Git keeps the file the run started with.
        run.main_file = published.main if published else run.main_file or code.main
        spec = {
            "target": target.runner_name,
            "code": code.runner_spec(secret, published),
            "auth": await context.auth(),
            "main": run.main_file,
            "spark": await context.spark(target.catalog, target.namespace),
            "parameters": run.parameters,
            "output_uri": context.environment.run_output_uri if run.keeps_output else None,
        }
        return RunnerSpec(
            runner="python",
            internet=Internet.FETCH,
            spec=spec,
            environment=published.environment if published else None,
        )


SCRIPT_EXECUTOR = ScriptExecutor()
