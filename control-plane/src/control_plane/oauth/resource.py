"""Where the MCP server and its authorization server are, as the caller reached them.

Built from the request, as the console login's callback is: the URL an agent was given is
the one its tokens are bound to. Behind a reverse proxy, the proxy must pass the original
host and scheme on (uvicorn's --proxy-headers).
"""

from starlette.requests import Request

MCP_PATH = "/mcp"
# RFC 9728: tells MCP clients which authorization server issues tokens for /mcp.
RESOURCE_METADATA_PATH = "/.well-known/oauth-protected-resource" + MCP_PATH


def base_url(request: Request) -> str:
    """The control plane's URL: also the authorization server's identifier (`issuer`)."""
    return str(request.base_url).rstrip("/")


def mcp_url(request: Request) -> str:
    """The MCP server's URL: the resource its tokens are for (their audience)."""
    return base_url(request) + MCP_PATH
