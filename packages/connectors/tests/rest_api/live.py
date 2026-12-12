"""The REST API example (`examples/source-rest-api/compose.yaml`), served in this process."""

import threading
import types
from collections.abc import Generator
from contextlib import contextmanager
from http.server import ThreadingHTTPServer

from ternakdata_connectors.base import Options
from ternakdata_connectors.testing import Live, example_file


@contextmanager
def start() -> Generator[Live]:
    shop = types.ModuleType("source_rest_api_server")
    exec(compile(example_file("rest-api", "server"), "server.py", "exec"), shop.__dict__)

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
