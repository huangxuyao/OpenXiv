import base64
import secrets

import httpx
import pymupdf
import pytest


@pytest.fixture
async def client(tmp_path):
    from backend.app.main import create_app

    app = create_app(tmp_path)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        ) as api:
            yield api


@pytest.fixture
def upstream(client, monkeypatch):
    # The ASGI client already exists. Replace only subsequently opened HTTP clients.
    constructor = httpx.AsyncClient

    def install(handler):
        def open_client(**kwargs):
            assert kwargs["trust_env"] is True
            return constructor(**kwargs, transport=httpx.MockTransport(handler))

        monkeypatch.setattr(httpx, "AsyncClient", open_client)

    return install


@pytest.fixture
def pdf():
    def generate(title=""):
        with pymupdf.open() as doc:
            doc.set_metadata({"title": title, "author": "A. Author"})
            for content in ("First page evidence", "Second page result"):
                doc.new_page().insert_text((40, 60), content)
            return doc.tobytes()

    return generate


@pytest.fixture
async def paper(client, pdf):
    response = await client.post(
        "/api/papers/ingest/upload", files={"file": ("study.pdf", pdf("Main Study"))}
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def png():
    with pymupdf.open() as doc:
        return doc.new_page(width=8, height=8).get_pixmap().tobytes("png")


@pytest.fixture
async def crop(client, paper, png):
    response = await client.post(f"/api/papers/{paper['id']}/crops", json={
        "page": 2, "bbox": [0, 0, 1, 1], "image_base64": base64.b64encode(png).decode(),
        "is_ppt_clip": True, "caption": "Figure 2 accuracy",
    })
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
async def configured(client):
    ref = {"provider_id": "lab", "model": "vision"}
    config = {
        "providers": [{"id": "lab", "name": "Lab", "base_url": "https://model.test/v1/",
                       "api_key": secrets.token_hex(16), "supports_vision": True, "models": ["vision"]}],
        "translation_model": ref, "chat_model": ref, "archive_model": ref,
        "feishu": {"wiki_url": "", "parent_node_token": "parent", "space_id": "s", "target_title": "Notes"},
    }
    response = await client.put("/api/settings", json=config)
    assert response.status_code == 200, response.text
    return config
