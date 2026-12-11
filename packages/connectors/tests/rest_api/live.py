"""The REST API example, `examples/source-rest-api/server.py`, served in this process."""

import importlib.util
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

from ternakdata_connectors.base import Options
from ternakdata_connectors.testing import Live

SERVER = Path(__file__).parents[4] / "examples" / "source-rest-api" / "server.py"


@contextmanager
def start() -> Generator[Live]:
    spec = importlib.util.spec_from_file_location("source_rest_api_server", SERVER)
    assert spec is not None and spec.loader is not None
    shop = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shop)

    server = ThreadingHTTPServer(("127.0.0.1", 0), shop.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield Live(
            settings={
                "base_url": f"http://127.0.0.1:{server.server_port}/v1",
                "auth": {"type": "bearer"},
                "check_path": "me",
            },
            secret=shop.TOKEN,
            wrong_secret="wrong-token",
            source={"resources": [{"name": "customers", "path": "customers", "mode": "replace"}]},
            table="customers",
            # The example listens on loopback.
            options=Options(allow_private=True),
        )
    finally:
        server.shutdown()
        server.server_close()
