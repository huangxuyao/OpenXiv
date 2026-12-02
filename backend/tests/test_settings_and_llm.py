import base64
import json
import secrets
import stat

import httpx
import pytest


def stream(*texts):
    events = [json.dumps({"choices": [{"delta": {"content": text}}]}, ensure_ascii=False)
              for text in texts]
    return httpx.Response(200, text="".join(f"data: {e}\n\n" for e in [*events, "[DONE]"]))


def events(response):
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    result = []
    for block in response.text.strip().split("\n\n"):
        name, payload = block.splitlines()
        result.append((name.removeprefix("event: "), json.loads(payload.removeprefix("data: "))))
    return result


async def test_settings_mask_roundtrip(client, configured, tmp_path):
    file = tmp_path / "settings.json"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    key = configured["providers"][0]["api_key"]
    mask = "sk-***" + key[-4:]
    for value in (mask, "", None):
        settings = (await client.get("/api/settings")).json()
        profile = settings["providers"][0]
        assert profile["api_key"] == mask and profile["has_api_key"] is True
        if value is None:
            del profile["api_key"]
        else:
            profile["api_key"] = value
        result = await client.put("/api/settings", json=settings)
        assert result.is_success and key not in result.text
        assert json.loads(file.read_text())["providers"][0]["api_key"] == configured["providers"][0]["api_key"]
    settings["providers"].append(dict(profile, id="other", api_key=""))
    result = await client.put("/api/settings", json=settings)
    assert result.json()["providers"][1]["has_api_key"] is False
    assert result.json()["feishu"] == configured["feishu"]


async def test_fresh_settings_and_local_provider_without_a_key(client, paper, monkeypatch):
    settings = (await client.get("/api/settings")).json()
    assert settings["providers"] == []
    assert settings["translation_model"] is settings["chat_model"] is settings["archive_model"] is None
    assert all(not value for value in settings["feishu"].values())

    endpoint = "http://127.0.0.1:11434/v1"
    ref = {"provider_id": "ollama", "model": "example"}
    settings.update(providers=[{"id": "ollama", "name": "Ollama", "base_url": endpoint, "models": ["example"]}],
                    chat_model=ref)
    assert (await client.put("/api/settings", json=settings)).is_success
    open_client = httpx.AsyncClient

    def provider(request):
        assert str(request.url) == endpoint + "/chat/completions"
        assert "Authorization" not in request.headers
        return stream("ok")

    def local_client(**kwargs):
        assert kwargs["trust_env"] is False
        return open_client(**kwargs, transport=httpx.MockTransport(provider))

    monkeypatch.setattr(httpx, "AsyncClient", local_client)
    probe = await client.post("/api/settings/test-provider", json={**ref, "base_url": endpoint})
    assert probe.is_success
    result = await client.post(f"/api/papers/{paper['id']}/chat", json={"message": "hello"})
    assert events(result)[-1][0] == "done"


@pytest.mark.parametrize(("operation", "payload"), [
    ("chat", {"message": "why?"}), ("overview/generate", {}), ("translate", {"text": "abc"}),
    ("archive/draft", {}),
])
async def test_missing_model_guides_to_settings(client, paper, operation, payload):
    response = await client.post(f"/api/papers/{paper['id']}/{operation}", json=payload)
    assert response.status_code == 400
    assert "设置" in response.json()["detail"] or "settings" in response.json()["detail"].lower()


async def test_translate_chat_context_history_and_overview(client, configured, crop, paper, png, upstream, pdf):
    requests = []

    def provider(request):
        assert request.url == "https://model.test/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer " + configured["providers"][0]["api_key"]
        body = json.loads(request.content)
        assert body["stream"] is True and body["model"] == "vision"
        requests.append(body["messages"])
        return stream("第一行\n", "结果 [P.2]")

    upstream(provider)
    root = f"/api/papers/{paper['id']}"
    secondary = (await client.post("/api/papers/ingest/upload", files={"file": ("x.pdf", pdf("Other study"))})).json()
    translation = events(await client.post(root + "/translate", json={"crop_id": crop["id"]}))
    assert translation[:2] == [("delta", {"text": "第一行\n"}), ("delta", {"text": "结果 [P.2]"})]
    assert translation[-1][0] == "done"
    data_url = "data:image/png;base64," + base64.b64encode(png).decode()
    assert requests[-1][-1]["content"][1]["image_url"]["url"] == data_url
    text_result = events(await client.post(root + "/translate", json={"text": "Equation $x$"}))
    assert text_result[-1][0] == "done" and "Equation $x$" in requests[-1][-1]["content"]
    args = {"message": "Compare methods", "crop_id": crop["id"], "quote_text": "quoted result",
            "quote_page": 2, "attached_paper_ids": [secondary["id"]]}
    conversation = events(await client.post(root + "/chat", json=args))
    assert conversation[-1][0] == "done"
    messages = (await client.get(root)).json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[0]["crop_id"] == crop["id"] and messages[0]["attached_paper_ids"] == [secondary["id"]]
    assert messages[1]["id"] == conversation[-1][1]["message_id"]
    prompt = json.dumps(requests[-1], ensure_ascii=False)
    for value in ("[Page 1]", "[P.2]", "quoted result", "Compare methods", "First page evidence", "Other study", data_url):
        assert value in prompt
    assert events(await client.post(root + "/chat", json={"message": "follow up"}))[-1][0] == "done"
    assert messages[1]["content"] in [m["content"] for m in requests[-1] if m["role"] == "assistant"]
    overview = events(await client.post(root + "/overview/generate"))
    assert overview[-1][1]["overview"] == (await client.get(root)).json()["overview"]
    for section in ("研究问题与价值", "前人不足与动机", "核心直觉与方法流程", "关键公式与架构要点", "核心实验与结论", "最脆弱假设与启发"):
        assert section in json.dumps(requests[-1], ensure_ascii=False)
    assert (await client.get("/api/papers")).json()[0]["message_count"] == 4
    assert (await client.delete(root + "/messages")).is_success
    assert (await client.get(root)).json()["messages"] == []


async def test_upstream_errors_are_terminal_events(client, configured, paper, upstream):
    root = f"/api/papers/{paper['id']}"
    for result in (httpx.Response(401), httpx.Response(200, text="data: {oops}\n\n"),
                   httpx.Response(200, text='data: {"choices":[{"delta":{"content":"partial"}}]}\n\n')):
        upstream(lambda _: result)
        response = events(await client.post(root + "/chat", json={"message": "why?"}))
        assert response[-1][0] == "error" and response[-1][1]["message"]
        assert (await client.get(root)).json()["messages"] == []


async def test_test_provider_and_vision_capability(client, configured, paper, crop, upstream):
    profile = configured["providers"][0]
    profile["supports_vision"] = False
    await client.put("/api/settings", json=configured)
    response = await client.post(f"/api/papers/{paper['id']}/translate", json={"crop_id": crop["id"]})
    assert response.status_code == 400
    def provider(req):
        assert req.headers["authorization"] == "Bearer " + configured["providers"][0]["api_key"]
        return stream("ok")
    upstream(provider)
    response = await client.post("/api/settings/test-provider", json={
        "base_url": profile["base_url"], "api_key": "sk-***" + configured["providers"][0]["api_key"][-4:], "model": "vision", "provider_id": "lab",
    })
    assert response.is_success


def test_budget_keeps_first_pages_and_whole_markers():
    from backend.app.services.llm import bounded_paper

    source = "[Page 1]\nIntro\n[Page 2]\n" + "x" * 2000 + "\n[Page 3]\nAppendix"
    bounded = bounded_paper(source, 120)
    assert len(bounded) <= 120 and "[Page 1]\nIntro" in bounded and "[Page 2]" in bounded
    assert "Appendix" not in bounded and "截断" in bounded


@pytest.mark.parametrize("change", ["key", "model", "provider"])
async def test_incomplete_role_binding_fails_before_stream(client, configured, paper, change):
    if change == "key":
        configured["providers"][0].update(id="new", api_key="")
        configured["chat_model"] = {"provider_id": "new", "model": "vision"}
    elif change == "model":
        configured["providers"][0]["models"] = ["different"]
    else:
        configured["providers"] = []
    assert (await client.put("/api/settings", json=configured)).is_success
    response = await client.post(f"/api/papers/{paper['id']}/chat", json={"message": "why?"})
    assert response.status_code == 400 and "设置" in response.json()["detail"]


async def test_explicit_model_override_and_provider_key_isolation(client, configured, paper, upstream):
    profile = dict(configured["providers"][0], id="other", api_key=secrets.token_hex(16), models=["fast"])
    configured["providers"].append(profile)
    await client.put("/api/settings", json=configured)
    def provider(req):
        assert req.headers["authorization"] == "Bearer " + profile["api_key"]
        assert json.loads(req.content)["model"] == "fast"
        return stream("answer")
    upstream(provider)
    res = await client.post(f"/api/papers/{paper['id']}/translate", json={
        "text": "sample", "model_ref": {"provider_id": "other", "model": "fast"}})
    assert events(res)[-1][1]["model"] == "fast"
    res = await client.post("/api/settings/test-provider", json={
        "base_url": "https://unrelated.test/v1", "api_key": "sk-***" + configured["providers"][0]["api_key"][-4:], "model": "vision", "provider_id": "lab"})
    assert res.status_code == 400


async def test_truncated_model_output_is_not_saved_as_complete(client, configured, paper, upstream):
    root = f"/api/papers/{paper['id']}"
    partial = 'data: {"choices":[{"delta":{"content":"half an answer"},"finish_reason":"length"}]}\n\ndata: [DONE]\n\n'
    upstream(lambda _: httpx.Response(200, text=partial))
    response = events(await client.post(root + "/chat", json={"message": "why?"}))
    assert response[-1][0] == "error" and (await client.get(root)).json()["messages"] == []


async def test_moved_provider_preserves_key_without_sending_it_to_new_origin(client, configured, paper, upstream, tmp_path):
    settings = (await client.get("/api/settings")).json()
    settings["providers"][0]["base_url"] = "https://new-provider.test/v1"
    result = await client.put("/api/settings", json=settings)
    assert result.is_success and json.loads((tmp_path / "settings.json").read_text())["providers"][0]["api_key"] == configured["providers"][0]["api_key"]

    replacement = secrets.token_hex(16)

    def new_provider(request):
        assert request.headers["authorization"] == "Bearer " + replacement
        return stream("ok")

    upstream(new_provider)
    probe = {"provider_id": "lab", "base_url": "https://new-provider.test/v1", "model": "vision"}
    assert (await client.post("/api/settings/test-provider", json=probe)).status_code == 400
    route = f"/api/papers/{paper['id']}/chat"
    assert (await client.post(route, json={"message": "hello"})).status_code == 400
    settings["providers"][0]["api_key"] = replacement
    await client.put("/api/settings", json=settings)
    assert events(await client.post(route, json={"message": "hello"}))[-1][0] == "done"


async def test_translation_session_lifecycle(client, configured, paper, pdf, monkeypatch, upstream):
    root = f"/api/papers/{paper['id']}"
    other = (await client.post("/api/papers/ingest/upload", files={"file": ("other.pdf", pdf("Other"))})).json()
    other_root = f"/api/papers/{other['id']}"
    upstream(lambda _: stream("译", "文"))
    saved = []
    # Insert out of timestamp order, with a tie, to exercise both ordering keys.
    for index, day in enumerate((2, 1, 1)):
        stamp = f"2026-01-0{day}T00:00:00+00:00"
        monkeypatch.setattr("backend.app.db.now", lambda stamp=stamp: stamp)
        source = f"Passage {index}"
        result = events(await client.post(root + "/translate", json={"text": source, "page": 2, "target_lang": "zh"}))
        event, payload = result[-1]
        assert event == "done" and payload["model"] == "vision"
        item = payload["translation"]
        assert item == {"id": item["id"], "paper_id": paper["id"], "source_text": source, "page": 2,
                        "crop_id": None, "translated_text": "译文", "target_lang": "zh", "model": "vision",
                        "created_at": stamp}
        saved.append(item)

    detail = (await client.get(root)).json()
    assert detail["translations"] == [saved[1], saved[2], saved[0]]
    assert detail["translation_count"] == 3
    assert next(p for p in (await client.get("/api/papers")).json() if p["id"] == paper["id"])["translation_count"] == 3
    other_item = events(await client.post(other_root + "/translate", json={"text": "Other paper"}))[-1][1]["translation"]
    item_path = "/translations/" + saved[1]["id"]
    assert (await client.delete(other_root + item_path)).status_code == 404
    response = await client.delete(root + item_path)
    assert response.status_code == 204 and response.content == b""
    assert (await client.delete(root + item_path)).status_code == 404
    assert (await client.get(root)).json()["translations"] == [saved[2], saved[0]]
    response = await client.delete(root + "/translations")
    assert response.status_code == 204 and response.content == b""
    detail = (await client.get(root)).json()
    assert detail["translations"] == [] and detail["translation_count"] == 0
    assert (await client.get(other_root)).json()["translations"] == [other_item]


async def test_crop_translation_uses_vision_fallback_and_survives_crop_deletion(client, configured, paper, crop, upstream):
    configured["providers"].append(dict(configured["providers"][0], id="text", models=["text"], supports_vision=False))
    configured["translation_model"] = {"provider_id": "text", "model": "text"}
    assert (await client.put("/api/settings", json=configured)).is_success
    upstream(lambda _: stream("图中公式"))
    root = f"/api/papers/{paper['id']}"
    payload = {"crop_id": crop["id"]}
    assert (await client.post(root + "/translate", json={**payload, "model_ref": configured["translation_model"]})).status_code == 400
    event, done = events(await client.post(root + "/translate", json=payload))[-1]
    assert event == "done" and done["model"] == "vision"
    item = done["translation"]
    assert item["page"] == crop["page"]
    assert item["crop_id"] == crop["id"] and item["translated_text"] == "图中公式" and item["model"] == "vision"
    assert (await client.delete(root + "/crops/" + crop["id"])).status_code == 204
    assert (await client.get(root)).json()["translations"] == [dict(item, crop_id=None)]


async def test_crop_deleted_while_translating(client, configured, paper, crop, upstream):
    root = f"/api/papers/{paper['id']}"

    async def provider(_):
        assert (await client.delete(root + "/crops/" + crop["id"])).status_code == 204
        return stream("公式译文")

    upstream(provider)
    event, done = events(await client.post(root + "/translate", json={"crop_id": crop["id"], "page": crop["page"]}))[-1]
    assert event == "done"
    saved = done["translation"]
    assert saved["crop_id"] is None and saved["translated_text"] == "公式译文" and saved["page"] == crop["page"]
    assert (await client.get(root)).json()["translations"] == [saved]


async def test_interrupted_translation_is_not_saved(client, configured, paper, upstream):
    upstream(lambda _: httpx.Response(200, text='data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'))
    root = f"/api/papers/{paper['id']}"
    assert events(await client.post(root + "/translate", json={"text": "Incomplete"}))[-1][0] == "error"
    assert (await client.get(root)).json()["translations"] == []
