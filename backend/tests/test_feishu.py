import json
from pathlib import Path
import subprocess

import httpx
import pytest
from lxml import etree

from backend.app.services import feishu


@pytest.fixture(autouse=True)
def lark_installation(tmp_path, monkeypatch):
    cli = tmp_path / "lark-cli"
    cli.touch()
    cli.chmod(0o700)
    monkeypatch.setenv("OPENXIV_LARK_CLI", str(cli))


@pytest.mark.parametrize("target", ["https://lab.feishu.cn/wiki/wiki123?from=home",
                                    "https://lab.larksuite.com/wiki/wiki123",
                                    "https://lab.doubao.com/wiki/wiki123", "wiki123"])
async def test_wiki_resolution(client, monkeypatch, target):
    def run(argv, **kw):
        assert kw["shell"] is False
        assert argv[1:] == ["wiki", "+node-get", "--as", "user", "--node-token", "wiki123", "--format", "json"]
        return subprocess.CompletedProcess(argv, 0, json.dumps({"data": {
            "node_token": "wiki123", "space_id": "space", "title": "Lab"}}), "")
    monkeypatch.setattr(subprocess, "run", run)
    result = await client.post("/api/settings/test-feishu", json={"wiki_url_or_token": target})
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
        assert argv[5:9] == ["--doc-format", "xml", "--content", "@./draft.xml"]
        assert argv[9:] == (["--parent-token", "parent"] if parent is None else ["--parent-position", "my_library"])
        stage = Path(kw["cwd"])
        assert stage.parent == folder / "_lark_stage"
        xml = (stage / "draft.xml").read_text()
        assert (folder / "archive_draft.xml").read_text() == xml
        root = etree.fromstring(f"<doc>{xml}</doc>")
        assert root.findtext("title") == title
        image = root.find("img")
        assert image.get("caption") == "Figure 2 accuracy"
        assert (stage / image.get("path")[1:]).read_bytes() == (folder / "crops" / (crop["id"] + ".png")).read_bytes()
        assert (folder / "archive_draft.md").read_text() == "# Edited"
        data = {"document_id": "doc123", "url": "https://lab.feishu.cn/wiki/abc",
                "warnings": ["media warning"] if failed else []}
        return subprocess.CompletedProcess(argv, 0, json.dumps({"data": data}), "")
    monkeypatch.setattr(subprocess, "run", run)
    body = {"title": title, "markdown": "# Edited", "crop_ids": [crop["id"]]}
    if parent is not None:
        body["parent_node_token"] = parent
    result = await client.post(f"/api/papers/{paper['id']}/archive/publish", json=body)
    assert result.status_code == 200, result.text
    archive = result.json()
    assert calls == ["+create"] and archive["document_id"] == "doc123"
    assert archive["uploaded_crops"] == 1 and archive["warnings"] == (["media warning"] if failed else [])
    assert not list((folder / "_lark_stage").glob("*"))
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


def test_native_blocks_figures_and_math(tmp_path, png):
    class Sources:
        def png(self, paper_id, crop_id):
            assert paper_id == "paper"
            return tmp_path / "source.png"

    (tmp_path / "source.png").write_bytes(png)
    crops = [{"id": id_, "page": page, "caption": id_} for id_, page in (
        ("inline", 1), ("alias", 1), ("page", 2), ("tail", 11))]
    md = r"""# Duplicate
## Method
#### Comparisons
> [!TIP]
> **结论**：$j < t$ 且 $r > 2$。

> Quote & explain

之前 ![图 "A" & B](crop:inline) 之后

[[FIGURE:alias]]

引用 [P.2]

## Results
| 条件 | 结果 |
| --- | --- |
| **$2.0\times$** | *通过* |

1. Item
   - Child with [site](https://lab.test/?a=1&b=2)

$$
a & b < c
$$

```py
x = "$ raw $"  # [[FIGURE:tail]]
```
"""
    xml, _, count = feishu.markdown_to_lark_xml("Original <paper>", md, crops, Sources(), "paper", tmp_path)
    root = etree.fromstring(f"<doc>{xml}</doc>")
    assert root[0].tag == "title" and root[0].text == "Original <paper>"
    assert root.xpath("h1/text()") == ["Method", "Results"] and root.findtext("h2") == "Comparisons"
    assert root.find("callout").get("background-color") == "light-blue"
    assert root.xpath("callout/p/latex/text()") == ["j < t", "r > 2"]
    assert root.findtext("blockquote/p") == "Quote & explain"
    assert root.xpath("img/@path") == [f"@./assets/{c['id']}.png" for c in crops]
    first = root.find("img")
    assert first.get("caption") == '图 "A" & B'
    assert first.getprevious().text.strip() == "之前" and first.getnext().text.strip() == "之后"
    assert root.xpath("img")[2].getprevious().text == "引用 [P.2]"
    assert root[-1].tag == "img" and count == 4
    assert len(list((tmp_path / "assets").glob("*.png"))) == 4
    assert len(root.xpath("table/colgroup/col")) == 2
    assert root.find("table/thead/tr/th").get("background-color") == "light-gray"
    assert root.findtext("table/tbody/tr/td/p/latex") == r"2.0\times"
    assert root.findtext("table/tbody/tr/td/p/em") == "通过"
    assert root.xpath("ol/li/ul/li//a/@href") == ["https://lab.test/?a=1&b=2"]
    assert root.findtext("p[@align='center']/latex") == "a & b < c"
    assert root.findtext("pre[@lang='py']/code") == 'x = "$ raw $"  # [[FIGURE:tail]]'
    assert "**" not in xml and "Duplicate" not in xml


def test_currency_math_captions_and_code_are_distinct(tmp_path):
    source = tmp_path / "img.png"
    source.write_bytes(b"png")

    class Library:
        def png(self, *_):
            return source

    md = '成本 $5 $x$；缩放 $3x$。\n\n> [NOTE] 之前 ![公式 $z^r$](crop:a) 之后\n\n```py\n\tprint("$ x $")\n```'
    xml, embedded, count = feishu.markdown_to_lark_xml("Title", md, [{"id": "a", "page": 1}], Library(), "p", tmp_path)
    doc = etree.fromstring(f"<doc>{xml}</doc>")
    assert doc.xpath("p/latex/text()") == ["x", "3x"] and "$5 " in doc.find("p").text
    assert doc.xpath("img/@caption") == ["公式 zʳ"]
    assert doc.find("img").getprevious().tag == doc.find("img").getnext().tag == "callout"
    assert doc.findtext("pre/code") == '\tprint("$ x $")'
    assert [crop["id"] for crop in embedded] == ["a"] and count == 1


async def test_missing_selected_asset_aborts_before_cli(client, paper, crop, tmp_path, monkeypatch):
    folder = tmp_path / "papers" / paper["id"]
    (folder / "crops" / (crop["id"] + ".png")).unlink()
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("created incomplete document"))
    response = await client.post(f"/api/papers/{paper['id']}/archive/publish", json={
        "title": "Title", "markdown": "## Test", "crop_ids": [crop["id"]], "parent_node_token": ""})
    assert response.status_code >= 400 and crop["id"] in response.json()["detail"]
    assert not (folder / "_lark_stage").exists()
    assert (await client.get("/api/papers")).json()[0]["feishu_url"] is None


def test_fenced_list_item_callout_and_continuations(tmp_path):
    md = """- ~~~py
  	print("$ example $")
  ~~~
- Result **one**
  next line
  1. Nested *two*

> [IMPORTANT]
> ```js
> x = 1
> ```
> Follow-up
"""
    xml, _, count = feishu.markdown_to_lark_xml("Test", md, [], None, "p", tmp_path)
    doc = etree.fromstring(f"<doc>{xml}</doc>")
    assert count == 0
    assert doc.findtext("ul/li/pre/code") == '\tprint("$ example $")'
    assert doc.xpath("ul/li[2]/b/text()") == ["one"]
    assert doc.findtext("ul/li[2]/ol/li/em") == "two"
    assert doc.findtext("pre/code") == "x = 1" and doc.findtext("callout/p") == "Follow-up"


def test_inline_crop_with_page_citation_brackets_stays_in_section(tmp_path):
    class FakeLibrary:
        def png(self, paper_id, crop_id):
            path = tmp_path / f"{crop_id}.png"
            path.write_bytes(b"PNG")
            return path

    crops = [{"id": "c1", "page": 1, "caption": "Arch"}, {"id": "c2", "page": 2, "caption": "Bench"}]
    md = (
        "## Method\n\nEarlier mention [P.2].\n\n![Figure 1: Arch [P.1]](crop:c1)\n\n"
        "## Results\n\nTable summary.\n\n![Figure 2: Bench [P.2]](crop:c2)\n\nClosing."
    )
    xml, embedded, count = feishu.markdown_to_lark_xml("Paper", md, crops, FakeLibrary(), "p", tmp_path / "stage")
    doc = etree.fromstring(f"<doc>{xml}</doc>")
    tags = [el.tag for el in doc]
    assert count == 2 and [c["id"] for c in embedded] == ["c1", "c2"]
    assert tags == ["title", "h1", "p", "img", "h1", "p", "img", "p"]
    assert doc.xpath("img/@caption") == ["Figure 1: Arch [P.1]", "Figure 2: Bench [P.2]"]
