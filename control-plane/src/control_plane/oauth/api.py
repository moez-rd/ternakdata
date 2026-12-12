"""The consent page's API, connected apps, and the MCP clients platform admins register."""

from uuid import UUID

from fastapi import APIRouter, status

from control_plane.deps import OAuthServiceDep
from control_plane.oauth.schemas import (
    AuthorizationRead,
    ConnectedAppRead,
    Decision,
    DecisionRead,
    McpClientCreate,
    McpClientRead,
)
from control_plane.oauth.service import connected_app

router = APIRouter()


@router.get("/authorizations/{authorization_id}", tags=["connected apps"])
async def get_authorization(authorization_id: UUID, service: OAuthServiceDep) -> AuthorizationRead:
    """A sign-in request of an agent, waiting for the caller's consent."""
    return await service.get_authorization(authorization_id)


@router.post("/authorizations/{authorization_id}", tags=["connected apps"])
async def decide(authorization_id: UUID, data: Decision, service: OAuthServiceDep) -> DecisionRead:
    """Lets the agent act as the caller, or not. Either way, the browser goes back to it."""
    return await service.decide(authorization_id, data.allow)


@router.get("/connected-apps", tags=["connected apps"])
async def list_connected_apps(service: OAuthServiceDep) -> list[ConnectedAppRead]:
    return [connected_app(a) for a in await service.list_apps()]


@router.delete(
    "/connected-apps/{app_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["connected apps"]
)
async def disconnect(app_id: UUID, service: OAuthServiceDep) -> None:
    """Revokes the app's tokens at once; its next sign-in asks for consent again."""
    await service.disconnect(app_id)


@router.get("/mcp-clients", tags=["mcp clients"])
async def list_mcp_clients(service: OAuthServiceDep) -> list[McpClientRead]:
    return await service.list_clients()


@router.post("/mcp-clients", status_code=status.HTTP_201_CREATED, tags=["mcp clients"])
async def create_mcp_client(data: McpClientCreate, service: OAuthServiceDep) -> McpClientRead:
    return await service.create_client(data)


@router.delete(
    "/mcp-clients/{client_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["mcp clients"]
)
async def delete_mcp_client(client_id: UUID, service: OAuthServiceDep) -> None:
    await service.delete_client(client_id)
