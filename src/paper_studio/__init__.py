import os
import socket
import sys
from contextlib import ExitStack
from pathlib import Path

import uvicorn


def main() -> None:
    """Run OpenXiv from a source checkout on a single HTTP port."""
    if not Path("backend/app/main.py").is_file():
        raise SystemExit("Run openxiv from the repository root.")
    # Console entry points run from the virtualenv bin directory on sys.path.
    sys.path.insert(0, str(Path.cwd()))
    host = os.getenv("OPENXIV_HOST") or os.getenv("HOST") or "127.0.0.1"
    port = int(os.getenv("OPENXIV_PORT") or os.getenv("PORT") or "8788")
    try:
        records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        if host != socket.gethostname():
            raise
        print(f"{host} is unavailable. Using loopback.", flush=True)
        records = socket.getaddrinfo("127.0.0.1", port, type=socket.SOCK_STREAM)

    # The advertised loopback URL must work even when mDNS resolves only to a LAN address.
    family, _, _, _, address = next((record for record in records if record[0] == socket.AF_INET), records[0])
    with ExitStack() as stack:
        primary = stack.enter_context(socket.create_server(address[:2], family=family))
        sockets = [primary]
        if address[0] not in {"127.0.0.1", "0.0.0.0"}:
            sockets.append(stack.enter_context(socket.create_server(("127.0.0.1", port))))
        print(f"OpenXiv  http://127.0.0.1:{port}", flush=True)
        app = uvicorn.Config("backend.app.main:app", host=host, port=port)
        uvicorn.Server(app).run(sockets=sockets)
