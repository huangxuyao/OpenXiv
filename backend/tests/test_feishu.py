import json
from pathlib import Path
import subprocess

import httpx
import pytest


@pytest.fixture(autouse=True)
def lark_installation(tmp_path, monkeypatch):
    cli = tmp_path / "lark-cli"
    cli.touch()
    cli.chmod(0o700)
    monkeypatch.setenv("OPENXIV_LARK_CLI", str(cli))


async def test_wiki_resolution(client, monkeypatch):
    def run(argv, **kw):
        assert kw["shell"] is False
        assert argv[1:] == ["wiki", "+node-get", "--as", "user", "--node-token", "wiki123", "--format", "json"]
        return subprocess.CompletedProcess(argv, 0, json.dumps({"data": {
            "node_token": "wiki123", "space_id": "space", "title": "Lab"}}), "")
    monkeypatch.setattr(subprocess, "run", run)
    result = await client.post("/api/settings/test-feishu", json={"wiki_url_or_token": "https://lab.feishu.cn/wiki/wiki123?from=home"})
    assert result.json() == {"node_token": "wiki123", "space_id": "space", "title": "Lab"}


@pytest.mark.parametrize("location", ["override", "path", "home"])
def test_lark_cli_resolution(tmp_path, monkeypatch, location):
    from backend.app.services import feishu

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OPENXIV_LARK_CLI", raising=False)
    home_cli = tmp_path / ".local" / "opt" / "node-current" / "bin" / "lark-cli"
    path_cli = tmp_path / "lark-cli"
    override = tmp_path / "alternate lark-cli"
    home_cli.parent.mkdir(parents=True)
    home_cli.touch()
    home_cli.chmod(0o700)
    which = feishu.shutil.which
    monkeypatch.setattr(feishu.shutil, "which", lambda name: (
        (None if location == "home" else str(path_cli)) if name == "lark-cli" else which(name)
    ))
    if location == "override":
        override.touch()
        override.chmod(0o700)
        monkeypatch.setenv("OPENXIV_LARK_CLI", str(override))
    expected = {"override": override, "path": path_cli, "home": home_cli}[location]

    def run(argv, **kwargs):
        assert argv[0] == str(expected)
        return subprocess.CompletedProcess(argv, 0, '{"ok": true}', "")

    monkeypatch.setattr(subprocess, "run", run)
    assert feishu.invoke("wiki", "+node-get") == {"ok": True}


async def test_uninstalled_lark_does_not_spawn_process(client, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OPENXIV_LARK_CLI")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: pytest.fail("No installed lark-cli"))
    result = await client.post("/api/settings/test-feishu", json={"wiki_url_or_token": "wiki123"})
    assert result.status_code == 502 and "unavailable" in result.json()["detail"]


@pytest.mark.parametrize("parent,failed", [(None, False), ("", True)])
async def test_publish_persists_archive_and_media_result(client, configured, paper, crop, monkeypatch, tmp_path, parent, failed):
    folder = tmp_path / "papers" / paper["id"]
    calls = []
    title = "Methods & results"
    def run(argv, **kw):
        assert kw["shell"] is False and argv[3:5] == ["--as", "user"]
        calls.append(argv[2])
        if argv[2] == "+create":
            assert argv[5:11] == ["--doc-format", "markdown", "--title", title, "--content", "@" + str(folder / "archive_draft.md")]
            assert argv[11:] == (["--parent-token", "parent"] if parent is None else ["--parent-position", "my_library"])
            assert (folder / "archive_draft.md").read_text() == "# Edited"
            return subprocess.CompletedProcess(argv, 0, '{"data":{"document_id":"doc123","url":"https://lab.feishu.cn/wiki/abc"}}', "")
        assert argv[5:] == ["--doc", "doc123", "--file", str(folder / "crops" / (crop["id"] + ".png")),
                           "--align", "center", "--caption", "Figure 2 accuracy"]
        return subprocess.CompletedProcess(argv, int(failed), "{}", "media unavailable" if failed else "")
    monkeypatch.setattr(subprocess, "run", run)
    body = {"title": title, "markdown": "# Edited", "crop_ids": [crop["id"]]}
    if parent is not None:
        body["parent_node_token"] = parent
    result = await client.post(f"/api/papers/{paper['id']}/archive/publish", json=body)
    assert result.status_code == 200, result.text
    archive = result.json()
    assert calls == ["+create", "+media-insert"] and archive["document_id"] == "doc123"
    assert archive["uploaded_crops"] == int(not failed) and bool(archive["warnings"]) == failed
    assert (await client.get("/api/papers")).json()[0]["feishu_url"] == archive["url"]


async def test_draft_includes_entire_session_notes_and_selected_clips(client, paper, configured, crop, upstream):
    def llm(req):
        body = json.loads(req.content)
        nonlocal prompt
        prompt = json.dumps(body["messages"], ensure_ascii=False)
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"# Review title\\nDraft"}}]}\n\ndata: [DONE]\n\n')
    prompt = ""
    upstream(llm)
    root = f"/api/papers/{paper['id']}"
    await client.post(root + "/highlights", json={"page": 2, "text": "highlight evidence", "note": "ask about scale", "rects": []})
    for message in ("early question", "late question"):
        await client.post(root + "/chat", json={"message": message})
    response = await client.post(root + "/archive/draft", json={})
    assert response.status_code == 200 and response.json()["markdown"] == "# Review title\nDraft"
    assert response.json()["title"] == "Review title"
    for value in ("Second page result", "Figure 2 accuracy", "ask about scale", "highlight evidence", "early question", "late question", "Review title"):
        assert value in prompt
    await client.post(root + "/archive/draft", json={"include_crop_ids": []})
    assert "Figure 2 accuracy" not in prompt


async def test_nested_cli_response_and_configured_wiki_url(client, paper, configured, monkeypatch):
    configured["feishu"].update(wiki_url="https://lab.feishu.cn/wiki/target", parent_node_token="")
    await client.put("/api/settings", json=configured)
    def run(argv, **kwargs):
        if argv[1] == "wiki":
            assert argv[6] == "target"
            data = {"node": {"title": "Lab", "space_id": "s", "node_token": "parent123"}}
        else:
            assert argv[-2:] == ["--parent-token", "parent123"]
            data = {"document": {"document_id": "doc123", "url": "https://lab.feishu.cn/docx/doc123"}}
        return subprocess.CompletedProcess(argv, 0, json.dumps({"ok": True, "data": data}), "")
    monkeypatch.setattr(subprocess, "run", run)
    response = await client.post(f"/api/papers/{paper['id']}/archive/publish", json={"title": "Note", "markdown": "# Note"})
    assert response.is_success and response.json()["document_id"] == "doc123"


async def test_missing_cli_and_failed_publish_leave_no_archive(client, paper, monkeypatch):
    def missing(*args, **kw):
        raise FileNotFoundError()
    monkeypatch.setattr(subprocess, "run", missing)
    response = await client.post(f"/api/papers/{paper['id']}/archive/publish", json={"title": "Note", "markdown": "# Note"})
    assert response.status_code == 502
    assert (await client.get("/api/papers")).json()[0]["feishu_url"] is None
