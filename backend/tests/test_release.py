import os
from pathlib import Path

import httpx
import pytest

from backend.app.main import create_app


@pytest.mark.parametrize("built", [False, True])
async def test_single_port_serves_spa_and_preserves_api(tmp_path, built):
    dist = tmp_path / "dist"
    if built:
        dist.mkdir()
        (dist / "favicon.svg").write_text("<svg/>")
        (dist / "index.html").write_text("<title>OpenXiv</title>")
        for folder in ("assets", "fonts", "pdf-assets"):
            (dist / folder).mkdir()
            (dist / folder / "example.txt").write_text(folder)
    app = create_app(tmp_path / "library", frontend_dist=dist)
    assert app.title == "OpenXiv"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        assert (await api.get("/api/health")).json() == {"status": "ok"}
        for path in ("/api", "/api/no-such-endpoint", "/api/health/extra"):
            response = await api.get(path)
            assert response.status_code == 404 and response.json() == {"detail": "Not Found"}
        icon = await api.get("/favicon.svg")
        if built:
            assert icon.headers["content-type"] == "image/svg+xml" and icon.text == "<svg/>"
        else:
            assert icon.status_code == 404
        for path in ("/", "/library?view=history", "/paper/1234.56789"):
            response = await api.get(path)
            assert response.status_code == (200 if built else 404)
            if built:
                assert response.text == "<title>OpenXiv</title>"
        for folder in ("assets", "fonts", "pdf-assets"):
            response = await api.get(f"/{folder}/example.txt")
            assert response.status_code == (200 if built else 404)
            if built:
                assert response.text == folder
            assert (await api.get(f"/{folder}/missing.js")).status_code == 404


def test_release_sources_have_no_private_home_paths():
    root = Path(__file__).resolve().parents[2]
    skip_dirs = {".git", ".venv", "node_modules", "dist", "data", "__pycache__", ".pytest_cache", ".agents", ".codex"}
    private_home = b"/Users/" + b"maxim"
    hits = []
    for directory, folders, files in os.walk(root):
        folders[:] = [folder for folder in folders if folder not in skip_dirs]
        for name in files:
            if name == "AGENTS.md" or name.startswith(".env"):
                continue
            path = Path(directory) / name
            if not path.is_symlink() and private_home in path.read_bytes():
                hits.append(str(path.relative_to(root)))
    assert not hits, hits


@pytest.mark.parametrize(("address", "expected"), [
    ("192.0.2.10", ["192.0.2.10", "127.0.0.1"]),
    ("127.0.0.1", ["127.0.0.1"]),
    ("0.0.0.0", ["0.0.0.0"]),
])
def test_launcher_binds_requested_host_and_advertised_loopback(monkeypatch, capsys, address, expected):
    import socket
    from contextlib import nullcontext
    from unittest.mock import Mock

    import paper_studio

    monkeypatch.setenv("OPENXIV_HOST", "reader.local")
    monkeypatch.setenv("OPENXIV_PORT", "9799")
    resolution = Mock(return_value=[(socket.AF_INET, socket.SOCK_STREAM, 0, "", (address, 9799))])
    monkeypatch.setattr(socket, "getaddrinfo", resolution)
    monkeypatch.setattr(socket, "create_server", lambda addr, **_: nullcontext(addr))
    server = Mock()
    monkeypatch.setattr(paper_studio.uvicorn, "Server", lambda _: server)
    paper_studio.main()
    resolution.assert_called_once_with("reader.local", 9799, type=socket.SOCK_STREAM)
    server.run.assert_called_once_with(sockets=[(host, 9799) for host in expected])
    assert "http://127.0.0.1:9799" in capsys.readouterr().out
