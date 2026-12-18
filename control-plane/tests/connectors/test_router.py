import httpx
import pytest

from ternakdata_connectors.registry import CONNECTORS

pytestmark = pytest.mark.anyio


async def test_every_connector_is_listed(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/connectors")

    assert response.status_code == 200
    by_kind = {c["kind"]: c for c in response.json()}
    assert set(by_kind) == set(CONNECTORS)
    postgres = by_kind["postgres"]
    assert postgres["title"] == "PostgreSQL"
    assert postgres["capabilities"] == ["check", "list_objects", "incremental", "merge"]
    assert postgres["secret"] == {
        "label": "Password",
        "description": "The user's password",
        "always": True,
    }
    assert (postgres["source_items"], postgres["source_scope"]) == ("tables", "db_schema")
    assert postgres["settings_schema"]["required"] == ["host", "database", "user"]
    assert postgres["source_schema"]["properties"]["db_schema"]["default"] == "public"
    rest_api = by_kind["rest_api"]
    assert "sample" in rest_api["capabilities"]
    assert rest_api["secret"]["always"] is False
    assert (rest_api["source_items"], rest_api["source_scope"]) == ("resources", None)
    assert (postgres["reads"], rest_api["reads"], by_kind["s3"]["reads"]) == (
        "rows",
        "rows",
        "files",
    )
