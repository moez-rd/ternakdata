"""The workspace endpoints, as the local user (a platform admin, with no private workspace).
Who may call what is tested in test_access."""

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.workspaces.blobs import delete_unused_blobs
from control_plane.workspaces.models import Workspace, WorkspaceBlob, WorkspaceFile

pytestmark = pytest.mark.anyio

WORKSPACES = "/api/v1/projects/@sales/workspaces"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"display_name": "sales"})


@pytest.fixture
async def team(client: httpx.AsyncClient) -> str:
    [shared] = (await client.get(WORKSPACES)).json()
    assert shared["private"] is False
    return f"{WORKSPACES}/{shared['id']}"


async def write(client: httpx.AsyncClient, team: str, path: str, content: str = "") -> dict:
    created = await client.post(f"{team}/files", json={"path": path, "content": content})
    assert created.status_code == 201, created.text
    return created.json()


async def listing(client: httpx.AsyncClient, team: str, path: str = "") -> list[str]:
    response = await client.get(f"{team}/folders", params={"path": path})
    assert response.status_code == 200, response.text
    return [entry["name"] for entry in response.json()["entries"]]


async def test_file_types_are_listed(client: httpx.AsyncClient) -> None:
    types = (await client.get("/api/v1/workspace-file-types")).json()

    assert [t["extension"] for t in types] == [".sql", ".py", ".ipynb", ".txt", ".yml"]
    assert types[2] == {
        "extension": ".ipynb",
        "media_type": "application/x-ipynb+json",
        "editor": "notebook",
        "language": "python",
    }


async def add(client: httpx.AsyncClient, name: str, *, private: bool = False) -> httpx.Response:
    return await client.post(WORKSPACES, json={"display_name": name, "private": private})


async def test_workspaces_come_and_go_with_the_project(
    client: httpx.AsyncClient, team: str, session: AsyncSession
) -> None:
    [shared] = (await client.get(WORKSPACES)).json()
    fields = ("display_name", "private", "builtin", "can_manage", "file_count")
    assert [shared[field] for field in fields] == ["Shared", False, True, False, 0]
    assert (await client.get(team)).json() == shared
    await write(client, team, "a.sql", "select 1")
    reports = (await add(client, "Reports")).json()
    await write(client, f"{WORKSPACES}/{reports['id']}", "b.sql", "select 2")

    deleted = await client.delete("/api/v1/projects/@sales", params={"confirm_name": "sales"})

    assert deleted.status_code == 204
    assert await session.scalar(select(func.count()).select_from(Workspace)) == 0
    assert await session.scalar(select(func.count()).select_from(WorkspaceFile)) == 0


async def test_a_workspace_is_added_renamed_and_deleted(client: httpx.AsyncClient) -> None:
    added = await add(client, "  Reports ")
    assert added.status_code == 201, added.text
    reports = added.json()
    fields = ("display_name", "private", "builtin", "can_manage", "file_count")
    assert [reports[field] for field in fields] == ["Reports", False, False, True, 0]
    url = f"{WORKSPACES}/{reports['id']}"
    await write(client, url, "a.sql")
    await add(client, "Drafts")

    renamed = await client.patch(url, json={"display_name": "Zebra"})
    assert (renamed.json()["display_name"], renamed.json()["id"]) == ("Zebra", reports["id"])
    assert (await client.get(url)).json()["file_count"] == 1
    # The built-in one first, then by name.
    names = [w["display_name"] for w in (await client.get(WORKSPACES)).json()]
    assert names == ["Shared", "Drafts", "Zebra"]

    assert (await client.delete(url)).status_code == 204
    assert (await client.get(url)).status_code == 404
    assert (await client.get(f"{url}/files", params={"path": "a.sql"})).status_code == 404


async def test_a_name_is_taken_whatever_its_case(client: httpx.AsyncClient) -> None:
    await add(client, "Reports")
    drafts = f"{WORKSPACES}/{(await add(client, 'Drafts')).json()['id']}"

    for refused in (
        await add(client, "REPORTS"),
        await add(client, "shared"),
        await client.patch(drafts, json={"display_name": "reports"}),
    ):
        assert (refused.status_code, refused.json()["field"]) == (409, "display_name")
    # Its own name, in another case, is free to it.
    assert (await client.patch(drafts, json={"display_name": "DRAFTS"})).status_code == 200


async def test_the_built_in_workspace_is_not_renamed_or_deleted(
    client: httpx.AsyncClient, team: str
) -> None:
    renamed = await client.patch(team, json={"display_name": "Team"})
    deleted = await client.delete(team)

    assert (renamed.status_code, deleted.status_code) == (409, 409)
    assert "is built in" in renamed.json()["detail"]
    assert (await client.get(team)).json()["display_name"] == "Shared"


async def test_only_a_member_has_private_workspaces(client: httpx.AsyncClient) -> None:
    refused = await add(client, "Drafts", private=True)

    assert (refused.status_code, refused.json()["detail"]) == (
        400,
        "Only members of project 'sales' have private workspaces in it",
    )


async def test_a_file_is_created_read_saved_and_deleted(
    client: httpx.AsyncClient, team: str
) -> None:
    created = await write(client, team, "q/daily.sql", "select 1")
    assert (created["revision"], created["size"], created["file_type"], created["updated_by"]) == (
        1,
        8,
        ".sql",
        None,
    )

    read = (await client.get(f"{team}/files", params={"path": "q/daily.sql"})).json()
    assert read == created
    saved = await client.put(
        f"{team}/files", params={"path": "q/daily.sql"}, json={"content": "select 2", "revision": 1}
    )
    assert (saved.json()["revision"], saved.json()["content"]) == (2, "select 2")

    gone = await client.delete(f"{team}/files", params={"path": "q/daily.sql", "revision": 2})
    assert gone.status_code == 204
    assert (await client.get(f"{team}/files", params={"path": "q/daily.sql"})).status_code == 404


async def test_a_stale_save_is_refused_and_overwrites_nothing(
    client: httpx.AsyncClient, team: str
) -> None:
    await write(client, team, "a.sql", "one")
    first = {"content": "two", "revision": 1}
    assert (await client.put(f"{team}/files", params={"path": "a.sql"}, json=first)).is_success

    stale = await client.put(
        f"{team}/files", params={"path": "a.sql"}, json={"content": "three", "revision": 1}
    )

    assert stale.status_code == 409
    assert "revision 2" in stale.json()["detail"]
    read = (await client.get(f"{team}/files", params={"path": "a.sql"})).json()
    assert (read["content"], read["revision"]) == ("two", 2)
    stale_delete = await client.delete(f"{team}/files", params={"path": "a.sql", "revision": 1})
    assert stale_delete.status_code == 409


async def test_saving_the_same_content_keeps_the_revision(
    client: httpx.AsyncClient, team: str
) -> None:
    await write(client, team, "a.sql", "one")
    same = await client.put(
        f"{team}/files", params={"path": "a.sql"}, json={"content": "one", "revision": 1}
    )
    assert same.json()["revision"] == 1


@pytest.mark.parametrize(
    "path",
    ["../a.sql", "a/../../b.sql", "/a.sql", "a//b.sql", "a\\b.sql", "%2e%2e/a.sql", "a/\x00.sql"],
)
async def test_path_traversal_is_refused(client: httpx.AsyncClient, team: str, path: str) -> None:
    created = await client.post(f"{team}/files", json={"path": path, "content": ""})
    assert created.status_code == 400
    read = await client.get(f"{team}/files", params={"path": path})
    assert read.status_code == 400
    folder = await client.get(f"{team}/folders", params={"path": path + "/"})
    assert folder.status_code == 400


async def test_an_unknown_extension_is_refused(client: httpx.AsyncClient, team: str) -> None:
    created = await client.post(f"{team}/files", json={"path": "notes.md", "content": ""})
    assert created.status_code == 400
    assert ".sql, .py, .ipynb, .txt" in created.json()["detail"]
    await write(client, team, "a.sql")
    moved = await client.post(f"{team}/files/move", json={"path": "a.sql", "to": "a.md"})
    assert moved.status_code == 400


async def test_an_invalid_notebook_is_refused(client: httpx.AsyncClient, team: str) -> None:
    created = await client.post(f"{team}/files", json={"path": "n.ipynb", "content": "{}"})
    assert created.status_code == 400
    assert "nbformat 4" in created.json()["detail"]
    # Its type follows the path, so renaming checks the content again.
    await write(client, team, "n.txt", "{}")
    moved = await client.post(f"{team}/files/move", json={"path": "n.txt", "to": "n.ipynb"})
    assert moved.status_code == 400


async def test_folders_list_one_level(client: httpx.AsyncClient, team: str) -> None:
    for path in ("b.sql", "a/x.sql", "a/deep/y.py", "c/z.txt", "a.py"):
        await write(client, team, path)

    assert await listing(client, team) == ["a/", "c/", "a.py", "b.sql"]
    assert await listing(client, team, "a") == ["deep/", "x.sql"]
    assert await listing(client, team, "a/deep/") == ["y.py"]
    assert await listing(client, team, "nothing") == []


async def test_renaming_a_folder_moves_everything_in_it_at_once(
    client: httpx.AsyncClient, team: str
) -> None:
    for path in ("src/a.sql", "src/lib/b.py", "srcs.sql", "other/c.sql"):
        await write(client, team, path, path)

    moved = await client.post(f"{team}/folders/move", json={"path": "src", "to": "app/code"})

    assert moved.json() == {"files": 2}
    assert await listing(client, team) == ["app/", "other/", "srcs.sql"]
    assert await listing(client, team, "app/code/lib") == ["b.py"]
    read = await client.get(f"{team}/files", params={"path": "app/code/lib/b.py"})
    assert read.json()["content"] == "src/lib/b.py"


@pytest.mark.parametrize(
    ("to", "status"),
    [("other", 409), ("srcs.sql/x", 409), ("src/inner", 400), ("", 400)],
)
async def test_a_folder_does_not_move_onto_something(
    client: httpx.AsyncClient, team: str, to: str, status: int
) -> None:
    for path in ("src/a.sql", "srcs.sql", "other/c.sql"):
        await write(client, team, path)

    moved = await client.post(f"{team}/folders/move", json={"path": "src", "to": to})

    assert moved.status_code == status
    assert await listing(client, team, "src") == ["a.sql"]


async def test_a_file_moves_but_not_onto_another(client: httpx.AsyncClient, team: str) -> None:
    await write(client, team, "a.sql", "a")
    await write(client, team, "b.sql", "b")

    taken = await client.post(f"{team}/files/move", json={"path": "a.sql", "to": "b.sql"})
    assert taken.status_code == 409
    below = await client.post(f"{team}/files/move", json={"path": "a.sql", "to": "b.sql/a.sql"})
    assert below.status_code == 409
    moved = await client.post(f"{team}/files/move", json={"path": "a.sql", "to": "q/a.sql"})
    assert (moved.json()["path"], moved.json()["content"]) == ("q/a.sql", "a")
    assert await listing(client, team) == ["q/", "b.sql"]


async def test_a_file_and_a_folder_do_not_share_a_path(
    client: httpx.AsyncClient, team: str
) -> None:
    await write(client, team, "a/b.sql")
    await write(client, team, "c.sql")

    for path in ("a/b.sql", "c.sql/d.sql"):
        created = await client.post(f"{team}/files", json={"path": path, "content": ""})
        assert created.status_code == 409


async def test_deleting_a_folder_deletes_what_it_holds(
    client: httpx.AsyncClient, team: str
) -> None:
    for path in ("a/x.sql", "a/b/y.sql", "ab.sql"):
        await write(client, team, path)

    deleted = await client.request("DELETE", f"{team}/folders", params={"path": "a"})

    assert deleted.json() == {"files": 2}
    assert await listing(client, team) == ["ab.sql"]
    again = await client.request("DELETE", f"{team}/folders", params={"path": "a"})
    assert again.status_code == 404


async def test_sizes_are_limited_per_file_and_per_workspace(
    client: httpx.AsyncClient, team: str
) -> None:
    # The tests' limits: 2000 bytes a file, 3000 a workspace.
    big = await client.post(f"{team}/files", json={"path": "big.sql", "content": "x" * 2001})
    assert big.status_code == 413
    await write(client, team, "a.sql", "x" * 2000)
    full = await client.post(f"{team}/files", json={"path": "b.sql", "content": "x" * 1001})
    assert full.status_code == 413
    await write(client, team, "b.sql", "x" * 1000)
    # Saving counts the new size in place of the old one.
    saved = await client.put(
        f"{team}/files", params={"path": "b.sql"}, json={"content": "y" * 1000, "revision": 1}
    )
    assert saved.status_code == 200


async def test_same_content_is_stored_once_and_unused_blobs_go(
    client: httpx.AsyncClient, team: str, session: AsyncSession
) -> None:
    await write(client, team, "a.sql", "same")
    await write(client, team, "b.sql", "same")
    blobs = select(func.count()).select_from(WorkspaceBlob)
    assert await session.scalar(blobs) == 1

    await client.put(
        f"{team}/files", params={"path": "a.sql"}, json={"content": "other", "revision": 1}
    )
    await client.request("DELETE", f"{team}/files", params={"path": "b.sql"})
    assert await session.scalar(blobs) == 2
    # Within the grace period, a blob stays: a save may be about to use it.
    assert await delete_unused_blobs(lambda: nullcontext(session)) == 0

    await session.execute(
        update(WorkspaceBlob).values(used_at=datetime.now(UTC) - timedelta(hours=2))
    )
    assert await delete_unused_blobs(lambda: nullcontext(session)) == 1
    assert await session.scalar(blobs) == 1
