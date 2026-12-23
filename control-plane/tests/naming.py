"""Lets HTTP tests address things by name. An id is only known once its thing exists, so
tests write `@name` for it: in paths (/projects/@sales/connections/@shop), in query
parameters and in JSON bodies ({"connection_id": "@shop"})."""

import json
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.connections.models import Connection
from control_plane.groups.models import Group
from control_plane.ingestions.models import Ingestion
from control_plane.jobs.models import Job
from control_plane.projects.models import Project
from control_plane.sharing.models import Collection, QueryEndpoint
from control_plane.targets.models import Target
from control_plane.transformations.models import Transformation
from control_plane.users.models import User
from control_plane.workspaces.models import Workspace

UNKNOWN = "0" * 12

# By the path segment before the id.
IN_PATHS: dict[str, Any] = {
    "projects": Project,
    "connections": Connection,
    "ingestions": Ingestion,
    "transformations": Transformation,
    "jobs": Job,
    "collections": Collection,
    "groups": Group,
    "endpoints": QueryEndpoint,
    "workspaces": Workspace,
}


class NamingTransport(httpx.ASGITransport):
    def __init__(self, app: FastAPI) -> None:
        super().__init__(app=app)
        self.state = app.state

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if "/@" in request.url.path or b"@" in request.url.query or b'"@' in request.content:
            async with self.state.runtime.open_db() as session:
                request = await _resolved(session, request)
        return await super().handle_async_request(request)


async def _resolved(session: AsyncSession, request: httpx.Request) -> httpx.Request:
    segments = request.url.path.split("/")
    project = None
    for index, segment in enumerate(segments):
        if not segment.startswith("@"):
            continue
        model = IN_PATHS[segments[index - 1]]
        query = select(model).where(model.display_name == segment[1:])
        if model is not Project:
            query = query.where(model.project_id == (project.id if project else None))
        if model is Workspace:
            query = query.where(Workspace.user_id.is_(None))
        found = await session.scalar(query)
        if model is Project:
            project = found
        segments[index] = found.short_id if found is not None else UNKNOWN

    async def body(value: Any) -> Any:
        if isinstance(value, list):
            return [await body(item) for item in value]
        if not isinstance(value, dict):
            return value
        return {key: await field(value, key) for key in value}

    async def field(owner: dict[str, Any], key: str) -> Any:
        value = owner[key]
        if not (isinstance(value, str) and value.startswith("@")):
            return await body(value)
        if key == "connection_id":
            query = select(Connection.short_id).where(Connection.display_name == value[1:])
        elif key == "run_as_id":
            query = select(User.short_id).where(User.name == value[1:])
            query = query.where(User.project_id == (project.id if project else None))
        elif key == "workspace_id":
            query = select(Workspace.short_id).where(
                Workspace.display_name == value[1:],
                Workspace.user_id.is_(None),
                Workspace.project_id == (project.id if project else None),
            )
        elif key == "id" and owner.get("kind") == "service_account":
            query = select(User.short_id).where(User.name == value[1:])
            query = query.where(User.project_id == (project.id if project else None))
        elif key == "id" and owner.get("kind") == "group":
            query = select(Group.short_id).where(
                Group.display_name == value[1:],
                Group.project_id == (project.id if project else None),
            )
        elif key in ("id", "target_id"):
            query = select(Target.short_id).where(Target.display_name == value[1:])
            if "kind" in owner:
                query = query.where(Target.kind == owner["kind"])
        else:
            return value
        return await session.scalar(query) or UNKNOWN

    content = request.content
    if b'"@' in content:
        content = json.dumps(await body(json.loads(content))).encode()
    params = await body(dict(request.url.params))
    url = request.url.copy_with(path=quote("/".join(segments)))
    if params != dict(request.url.params):
        url = url.copy_merge_params(params)
    headers = {k: v for k, v in request.headers.multi_items() if k != "content-length"}
    return httpx.Request(request.method, url, headers=headers, content=content or None)
