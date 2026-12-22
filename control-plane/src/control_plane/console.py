"""Serves the built console (console/dist) under /console, next to the API.

Console and API then share one origin, so the console needs no CORS and can later use
same-origin cookies. In development the console runs on Vite's dev server instead.
"""

from pathlib import Path, PurePath

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

PREFIX = "/console"

# Vite puts every bundled file in assets/ with a content hash in its name, so a new build
# never reuses a URL and browsers may keep these files for good.
IMMUTABLE = "public, max-age=31536000, immutable"
# Everything else, index.html first, is checked with the server on every load (ETag),
# so a new build is picked up at once.
REVALIDATE = "no-cache"
# No other site may frame the console: its consent page lets agents act as people, and a
# framed page could trick them into clicking Allow.
NO_FRAMES = {"Content-Security-Policy": "frame-ancestors 'none'", "X-Frame-Options": "DENY"}


class ConsoleFiles(StaticFiles):
    """Static files with a single-page-app fallback.

    A path that is not a file, such as /console/p/sales/catalogs, is a route of the console's
    router, so it gets index.html. A route may end like a file, as a workspace file's page does.
    A missing file where the build has its own, in assets/ or at the top with an extension,
    stays a 404, so a broken asset link fails visibly instead of returning HTML.
    """

    def __init__(self, directory: Path) -> None:
        if not (directory / "index.html").is_file():
            raise RuntimeError(f"No console build in {directory}: run `bun run console:build`")
        super().__init__(directory=directory)

    async def get_response(self, path: str, scope: Scope) -> Response:
        # `path` uses the OS separator (backslashes on Windows), so read it with PurePath.
        file = PurePath(path)
        is_asset = len(file.parts) > 1 and file.parts[0] == "assets"
        of_build = is_asset or (len(file.parts) == 1 and "." in file.name)
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or of_build:
                raise
            response = await super().get_response("index.html", scope)
        response.headers["Cache-Control"] = IMMUTABLE if is_asset else REVALIDATE
        response.headers.update(NO_FRAMES)
        return response


def mount_console(app: FastAPI, directory: Path) -> None:
    """Serves the console build in `directory` under /console, and sends / there."""
    app.mount(PREFIX, ConsoleFiles(directory), name="console")

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse(f"{PREFIX}/")
