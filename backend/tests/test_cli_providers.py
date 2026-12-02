import json
import os
import sys

import pytest

from backend.app.schemas import Provider
from backend.app.services import llm


@pytest.fixture
def stub_cli(tmp_path, monkeypatch):
    for name in ("CODEX", "AGY", "CLAUDE", "GEMINI"):
        monkeypatch.delenv(f"OPENXIV_{name}_CLI", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    def install(name, source):
        path = tmp_path / name
        path.write_text(f"#!{sys.executable}\nimport sys, json\nfrom pathlib import Path\n" + source)
        path.chmod(0o700)
    return install


@pytest.mark.parametrize("name", ["codex", "agy", "claude", "gemini"])
async def test_cli_roles_and_probe(client, stub_cli, name, paper):
    script = r"""
args = sys.argv[1:]
name = Path(sys.argv[0]).name
if args[0] == "exec":
    assert args[-2:] == ["--json", "-"] and "read-only" in args
    assert sys.stdin.read().strip()
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "OK"}}))
else:
    assert args[args.index("--model") + 1] == "demo"
    assert args[args.index("-p") + 1].startswith(("USER\n", "SYSTEM\n"))
    assert sys.stdin.read() == ""
    if name == "agy":
        assert "--disable-slash-commands" in args
    if name == "claude":
        assert args[args.index("--output-format") + 1] == "text"
        assert args[args.index("--tools") + 1] == ""
    if name == "gemini":
        assert args[args.index("--approval-mode") + 1] == "default"
    print("OK", end="")
"""
    stub_cli(name, script)
    kind = f"{name}_cli"
    profile = {"id": "local", "provider_type": kind, "name": "Local", "models": ["demo"], "supports_vision": True}
    ref = {"provider_id": "local", "model": "demo"}
    saved = await client.put("/api/settings", json={"providers": [profile], "chat_model": ref})
    assert saved.is_success and not saved.json()["providers"][0]["has_api_key"]
    assert saved.json()["providers"][0]["supports_vision"] is (name in {"codex", "agy"})
    assert (await client.post("/api/settings/test-provider", json={**ref, "provider_type": kind})).is_success
    reply = await client.post(f"/api/papers/{paper['id']}/overview/generate")
    assert "event: done" in reply.text and '"text": "OK"' in reply.text


@pytest.mark.parametrize("length", [40001, 100000])
async def test_agy_long_unicode_prompt(stub_cli, length):
    stub_cli("agy", """prompt = sys.argv[sys.argv.index("-p") + 1]
assert sys.stdin.read() == ""
print(json.dumps(prompt))
""")
    p = Provider(id="local", name="Local", provider_type="agy_cli")
    content = "论" * length + " final question"
    actual = json.loads(await llm.collect(p, "demo", [llm.message("user", content)]))
    if length == 40001:
        assert actual == "USER\n" + content
    else:
        assert 120000 <= len(actual.encode()) <= 180000
        assert llm.TRUNCATED in actual and actual.endswith("final question")


@pytest.mark.parametrize("name", ["codex", "agy", "claude", "gemini"])
async def test_cli_stderr_hint(stub_cli, name):
    stub_cli(name, """
if "exec" in sys.argv:
    print(json.dumps({"type": "turn.failed"}))
print("\\x1b[31mLogin expired\\x1b[0m Authorization: Bearer " + "private-value", file=sys.stderr)
sys.stderr.write(" " * 200000 + "END_OF_DEBUG_OUTPUT")
sys.exit(7)
""")
    with pytest.raises(llm.ModelError) as error:
        _ = [part async for part in llm.cli_completion(name + "_cli", "demo", [llm.message("user", "test")])]
    hint = str(error.value)
    assert "Login expired" in hint and "7" in hint
    assert len(hint) < 500 and "private-value" not in hint and "\x1b" not in hint
    assert "END_OF_DEBUG_OUTPUT" not in hint


async def test_cli_binary_override_and_home_fallback(stub_cli, tmp_path, monkeypatch):
    stub_cli("claude", 'print("home", end="")')
    stub_cli("alternate claude", 'print("override", end="")')
    home_bin = tmp_path / ".local" / "bin"
    home_bin.mkdir(parents=True)
    (tmp_path / "claude").rename(home_bin / "claude")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    p = Provider(id="local", name="Local", provider_type="claude_cli")
    messages = [llm.message("user", "test")]
    assert await llm.collect(p, "demo", messages) == "home"
    stub_cli("claude", 'print("path winner", end="")')
    assert await llm.collect(p, "demo", messages) == "path winner"
    monkeypatch.setenv("OPENXIV_CLAUDE_CLI", str(tmp_path / "alternate claude"))
    assert await llm.collect(p, "demo", messages) == "override"


async def test_gemini_treats_at_references_as_prompt_text(stub_cli):
    stub_cli("gemini", 'print(json.dumps(sys.argv[sys.argv.index("-p") + 1]))')
    p = Provider(id="local", name="Local", provider_type="gemini_cli")
    actual = await llm.collect(p, "demo", [llm.message("user", "Inspect @paper.txt")])
    assert json.loads(actual) == "USER\n" + r"Inspect \@paper.txt"


async def test_codex_final_file_and_image(stub_cli, png):
    import base64
    stub_cli("codex", """args = sys.argv[1:]
assert Path(args[args.index("-i") + 1]).read_bytes().startswith(b"\\x89PNG")
assert "data:image" not in sys.stdin.read()
Path(args[args.index("-o") + 1]).write_text("caption")
""")
    p = Provider(id="local", name="Local", provider_type="codex_cli")
    content = [{"type": "text", "text": "Describe"}, {"type": "image_url", "image_url": {
        "url": "data:image/png;base64," + base64.b64encode(png).decode()}}]
    assert await llm.collect(p, "demo", [llm.message("user", content)]) == "caption"


async def test_codex_text_deltas_do_not_duplicate_completed_item(stub_cli):
    stub_cli("codex", """
for event in [
    {"type": "item.completed", "item": {"type": "reasoning", "text": "ignored"}},
    {"type": "agent_message.delta", "item_id": "m", "delta": "first"},
    {"type": "item.completed", "item": {"id": "m", "type": "agent_message", "text": "first second"}},
]:
    print(json.dumps(event))
""")
    p = Provider(id="local", name="Local", provider_type="codex_cli")
    chunks = [s async for s in llm.completion(p, "demo", [llm.message("user", "test")])]
    assert chunks == ["first", " second"]


@pytest.mark.parametrize("name", ["agy", "claude", "gemini"])
async def test_cli_failure_is_terminal_for_sse(client, stub_cli, paper, name):
    stub_cli(name, 'print("partial")\nsys.exit(1)')
    ref = {"provider_id": "local", "model": "demo"}
    kind = name + "_cli"
    result = await client.put("/api/settings", json={"providers": [{"id": "local", "name": name,
        "provider_type": kind, "models": ["demo"]}], "chat_model": ref})
    assert result.is_success
    probe = await client.post("/api/settings/test-provider", json={**ref, "provider_type": kind})
    assert probe.status_code == 502 and "退出码 1" in probe.json()["detail"]
    base = f"/api/papers/{paper['id']}"
    reply = await client.post(base + "/overview/generate")
    assert "event: error" in reply.text and "event: done" not in reply.text
    assert not (await client.get(base)).json()["overview"]
