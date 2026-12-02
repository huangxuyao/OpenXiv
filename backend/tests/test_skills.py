import json

import pytest

from test_settings_and_llm import events, stream


def write_skill(tmp_path, name, role, instruction, *, label="本地 Skill", default=False, formats=None):
    folder = tmp_path / "skills" / name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "SKILL.md"
    formats_line = f"formats: {json.dumps(formats)}\n" if formats is not None else ""
    path.write_text(
        f"---\nname: {name}\nlabel: {label}\nrole: {role}\n"
        f"description: 自定义提示词\ndefault: {str(default).lower()}\n{formats_line}---\n\n{instruction}\n",
        encoding="utf-8",
    )
    return path


async def test_skill_catalog_lists_builtins_by_role(client):
    response = await client.get("/api/skills")
    assert response.is_success, response.text
    expected = {
        "analysis": {"paper-deep-reading": "深度精读", "academic-paper-review": "审稿评审",
                     "concise-overview": "3分钟速览"},
        "translation": {"academic-translation-zh": "学术中译", "bilingual-glossary": "精读+术语表",
                        "plain-explainer-zh": "通俗直译"},
        "archive": {"feishu-concise-doc": "飞书 / Lark 论文精读", "group-meeting-pptx": "组会汇报 PPT",
                    "word-research-memo": "Word 精读报告", "markdown-knowledge-note": "Markdown 知识笔记"},
    }
    catalog = response.json()
    assert {entry["id"]: entry["formats"] for entry in catalog["archive"]} == {
        "feishu-concise-doc": ["lark"], "group-meeting-pptx": ["pptx"],
        "word-research-memo": ["docx"], "markdown-knowledge-note": ["markdown"],
    }
    assert catalog.keys() == expected.keys()
    for role, entries in catalog.items():
        assert {entry["id"]: entry["label"] for entry in entries} == expected[role]
        assert [entry["id"] for entry in entries if entry["is_default"]] == [next(iter(expected[role]))]
        assert all(entry["label_en"] and entry["label_en"] != entry["label"]
                   and entry["description_en"] and entry["description_en"] != entry["description"]
                   for entry in entries)
        assert all(entry["name"] and entry["description"] and entry["source"] == "builtin"
                   and entry["role"] == role for entry in entries)


async def test_local_skill_overrides_builtin_and_registry_refreshes(client, tmp_path):
    initial = (await client.get("/api/skills")).json()
    broken = write_skill(tmp_path, "broken", "analysis", "Unused")
    broken.write_text("---\nname: [invalid yaml\n---\nUnused", encoding="utf-8")
    override = write_skill(tmp_path, "paper-deep-reading", "analysis", "Local prompt", label="精读覆盖")
    custom = write_skill(tmp_path, "custom-analysis", "analysis", "Custom default", default=True)
    catalog = (await client.get("/api/skills")).json()
    assert catalog["translation"] == initial["translation"]
    entries = {entry["id"]: entry for entry in catalog["analysis"]}
    assert "broken" not in entries
    assert entries["paper-deep-reading"]["label"] == "精读覆盖"
    assert entries["paper-deep-reading"]["label_en"] == "精读覆盖"
    assert entries["custom-analysis"]["description_en"] == "自定义提示词"
    assert entries["paper-deep-reading"]["source"] == "custom"
    assert [entry["id"] for entry in entries.values() if entry["is_default"]] == ["custom-analysis"]
    override.unlink()
    custom.unlink()
    assert (await client.get("/api/skills")).json() == initial


@pytest.mark.parametrize(("endpoint", "payload", "role", "default_marker"), [
    ("overview/generate", {}, "analysis", "一周复现"),
    ("chat", {"message": "Why?"}, "analysis", "一周复现"),
    ("translate", {"text": "Source equation"}, "translation", "术语一致"),
    ("archive/draft", {}, "archive", "30 秒"),
])
async def test_role_skill_in_actual_provider_prompt(client, configured, paper, tmp_path, upstream,
                                                   endpoint, payload, role, default_marker):
    prompts = []

    def provider(request):
        messages = json.loads(request.content)["messages"]
        assert messages[0]["role"] == "system"
        prompts.append(messages[0]["content"])
        return stream("# Draft\nText")

    upstream(provider)
    url = f"/api/papers/{paper['id']}/{endpoint}"

    async def generate(data):
        response = await client.post(url, json=data)
        assert response.is_success, response.text
        if endpoint != "archive/draft":
            assert events(response)[-1][0] == "done"
        return prompts[-1]

    assert default_marker in await generate(payload)
    stored = write_skill(tmp_path, "preferred", role, "Apply saved preference 137")
    write_skill(tmp_path, "explicit", role, "Apply request override 259")
    config_key = f"{role}_skill"
    configured[config_key] = "preferred"
    assert (await client.put("/api/settings", json=configured)).json()[config_key] == "preferred"
    assert (await client.get("/api/settings")).json()[config_key] == "preferred"
    assert "Apply saved preference 137" in await generate(payload)
    explicit = await generate(dict(payload, skill_id="explicit"))
    assert "Apply request override 259" in explicit and "Apply saved preference 137" not in explicit
    write_skill(tmp_path, "explicit", role, "Apply updated override 259")
    assert "Apply updated override 259" in await generate(dict(payload, skill_id="explicit"))
    stored.unlink()
    assert default_marker in await generate(payload)


@pytest.mark.parametrize(("fmt", "format_marker", "skill_marker"), [
    ("lark", "native Lark / Feishu paper note", "30 秒"),
    ("pptx", "ONLY a valid SlideDeck JSON object", "口头转场"),
    ("docx", "publication-grade Word research memo", "Executive Summary"),
    ("markdown", "Obsidian / Typora / GitHub Markdown knowledge note", "元数据引用块"),
])
async def test_archive_format_reaches_provider_and_draft(client, paper, crop, configured, upstream,
                                                        fmt, format_marker, skill_marker):
    configured["archive_skill"] = "feishu-concise-doc"
    assert (await client.put("/api/settings", json=configured)).is_success
    title = paper["title"]
    slide = {"title": "Results", "layout": "split_figure_left", "figure_id": crop["id"],
             "bullets": [{"lead": "Accuracy", "text": "Inspect the comparison."}]}
    deck = {"title": title, "authors": "A. Author", "subtitle": "Results", "slides": [slide]}

    def provider(request):
        system, source = json.loads(request.content)["messages"]
        assert format_marker in system["content"] and skill_marker in system["content"]
        assert f"- [FIGURE id={crop['id']} | page=P.2] Figure 2 accuracy" in source["content"]
        assert "读者阅读关注点" in source["content"]
        return stream(json.dumps(deck) if fmt == "pptx" else f"# 精读卡｜{title}\n\nResult " + r"\(x^2\)")

    upstream(provider)
    response = await client.post(f"/api/papers/{paper['id']}/archive/draft", json={"format": fmt})
    assert response.is_success, response.text
    data = response.json()
    assert data["format"] == fmt and data["title"] == title
    if fmt == "pptx":
        assert data["deck"]["slides"][0]["figure_id"] == crop["id"]
        assert "Results" in data["markdown"]
    else:
        assert data["deck"] is None and data["markdown"] == f"# {title}\n\nResult $x^2$"


async def test_invalid_generated_slide_deck_returns_provider_error(client, configured, paper, upstream):
    upstream(lambda request: stream("No slide deck was generated"))
    response = await client.post(f"/api/papers/{paper['id']}/archive/draft", json={"format": "pptx"})
    assert response.status_code == 502


def test_format_aware_custom_skill_selection(tmp_path):
    from backend.app.services.skills import SkillRegistry

    registry = SkillRegistry(tmp_path / "skills")
    write_skill(tmp_path, "local-slides", "archive", "local slide instructions", formats=["pptx"])
    write_skill(tmp_path, "legacy", "archive", "legacy archive instructions")
    assert registry.resolve("archive", "word-research-memo", fmt="pptx") == "local slide instructions"
    assert registry.resolve("archive", "legacy", fmt="pptx") == "legacy archive instructions"
    assert registry.resolve("archive", "local-slides", "legacy", fmt="pptx") == "legacy archive instructions"
    assert registry.resolve("archive", "local-slides") == "local slide instructions"


def test_archive_content_accepts_deck_only_and_rejects_empty_content():
    from pydantic import ValidationError
    from backend.app.schemas import ArchiveContent

    assert ArchiveContent(title="Study", deck={"slides": [{}]}).markdown == ""
    with pytest.raises(ValidationError):
        ArchiveContent(title="Study", markdown=" \n ", deck={})


async def test_export_with_deck_only_preserves_content(client, paper):
    root = f"/api/papers/{paper['id']}/archive/export"
    payload = {"title": paper["title"], "deck": {"slides": [{"title": "A measured result"}]}}
    markdown = await client.post(root + "/markdown", json=payload)
    assert markdown.is_success and "A measured result" in markdown.text
    invalid = await client.post(root + "/pptx", json={"title": "Invalid", "deck": {"slides": []}})
    assert invalid.status_code == 422


@pytest.mark.parametrize("skill_id", ["academic-translation-zh", "does-not-exist"])
async def test_invalid_chat_skill_returns_validation_error_before_model_call(client, paper, configured, upstream, skill_id):
    def unexpected(_):
        pytest.fail("The provider must not be called for an invalid skill")

    upstream(unexpected)
    response = await client.post(f"/api/papers/{paper['id']}/chat", json={"message": "Why?", "skill_id": skill_id})
    assert response.status_code == 422
    assert skill_id in response.json()["detail"]


async def test_overview_replaces_saved_result_with_requested_builtin(client, paper, configured, upstream):
    def provider(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        if "一周复现" in prompt:
            return stream("Deep reading result")
        assert "三分钟内可读完" in prompt
        return stream("Concise result")

    upstream(provider)
    url = f"/api/papers/{paper['id']}"

    for payload, expected in [({}, "Deep reading result"), ({"skill_id": "concise-overview"}, "Concise result")]:
        response = await client.post(url + "/overview/generate", json=payload)
        event, result = events(response)[-1]
        assert event == "done" and result["overview"] == expected
        assert (await client.get(url)).json()["overview"] == expected


@pytest.mark.parametrize(("endpoint", "payload"), [
    ("overview/generate", {}), ("chat", {"message": "Compare the baselines."}), ("archive/draft", {}),
])
async def test_english_generation_instructions(client, paper, configured, upstream, endpoint, payload):
    def provider(request):
        instruction = json.loads(request.content)["messages"][0]["content"]
        assert "English" in instruction
        return stream("# Findings")

    upstream(provider)
    response = await client.post(f"/api/papers/{paper['id']}/{endpoint}", json={**payload, "output_lang": "en"})
    assert response.is_success
    if endpoint != "archive/draft":
        assert events(response)[-1][0] == "done"
