from collections import deque
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from lxml import etree

from fastapi import HTTPException

from ..config import atomic_write
from ..db import Library
from .mathfmt import _markdown_tokens, latex_for_lark_xml, latex_to_unicode, normalize_markdown_math


def invoke(group, action, *args, cwd=None):
    if override := os.environ.get("OPENXIV_LARK_CLI"):
        cli = shutil.which(Path(override).expanduser())
    else:
        cli = shutil.which("lark-cli") or shutil.which(Path.home() / ".local" / "opt" / "node-current" / "bin" / "lark-cli")
    if not cli:
        raise HTTPException(502, "lark-cli is unavailable. Install it or set OPENXIV_LARK_CLI.")
    try:
        process = subprocess.run([cli, group, action, "--as", "user", *args],
                                 shell=False, capture_output=True, text=True, timeout=120, **({"cwd": cwd} if cwd is not None else {}))
    except FileNotFoundError as exc:
        raise HTTPException(502, "lark-cli is unavailable. Check your local installation.") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(502, f"Could not complete lark-cli {action}. Check Lark / Feishu before retrying.") from exc
    try:
        payload = json.loads(process.stdout or "{}")
    except ValueError:
        payload = None
    if process.returncode or not isinstance(payload, dict) or payload.get("ok") is False or payload.get("error"):
        raise HTTPException(502, f"lark-cli {action} failed. Check user login and target permissions.")
    return payload.get("data", payload)


def resolve_wiki_target(url_or_token):
    token = url_or_token.strip()
    if "://" in token:
        try:
            parsed = urlsplit(token)
            host = parsed.hostname or ""
            supported = any(host == domain or host.endswith("." + domain)
                            for domain in ("feishu.cn", "larksuite.com", "doubao.com"))
            path = parsed.path if parsed.scheme == "https" and supported else ""
        except ValueError:
            path = ""
        match = re.fullmatch(r"/wiki/([a-zA-Z0-9_-]+)/?", path)
        token = match.group(1) if match else ""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", token):
        raise HTTPException(400, "Enter a Wiki node token or /wiki/ URL")
    data = invoke("wiki", "+node-get", "--node-token", token, "--format", "json")
    node = data.get("node", data) if isinstance(data, dict) else None
    if not isinstance(node, dict) or not node.get("node_token") or not node.get("space_id"):
        raise HTTPException(502, "lark-cli returned incomplete Wiki node information")
    return {"node_token": node["node_token"], "space_id": node["space_id"], "title": node.get("title", "")}


def selected_crops(paper, ids):
    if ids is None:
        return [c for c in paper["crops"] if c["is_ppt_clip"]]
    crops = {c["id"]: c for c in paper["crops"]}
    try:
        return [crops[key] for key in dict.fromkeys(ids)]
    except KeyError as exc:
        raise HTTPException(404, "Selected crop does not belong to this paper") from exc


# Only crop IDs selected for this paper may become local upload paths.
_INLINE = re.compile(
    r"(?P<atom>\x00(?P<index>\d+)\x00)"
    r"|(?P<image>!\[(?P<caption>(?:\\.|\[[^\]\n]*\]|[^\[\]\\])*)\]\(crop:(?P<crop>[\w.-]+)\))"
    r"|\[\[FIGURE:(?P<figure>[\w.-]+)\]\]"
    r"|\[(?P<label>(?:\\.|[^\]\\])+)\]\((?P<url>(?:\\.|[^()\s]|\([^()]*\))+)\)"
    r"|\*\*(?P<strong>.+?)\*\*|\*(?P<em>[^*]+)\*"
    r"|\\(?P<escaped>[!-/:-@\[-`{-~])"
)
_ITEM = re.compile(r"^(?P<indent> *)(?P<mark>[-+*]|\d+[.)]) +(?P<text>.*)")
_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)(?:\s+#+)?\s*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*(.*)$")
_ALERT = re.compile(r"^\[!?(?:TIP|NOTE|IMPORTANT)\]\s*", re.I)
_SUMMARY = re.compile(r"^(?:\*\*)?(?:TL;?DR\b|一句话|核心结论)", re.I)
_PAGE = re.compile(r"\[P\.\s*(\d+)\]", re.I)
_INVALID_XML = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _add_text(parent, text):
    if len(parent):
        parent[-1].tail = (parent[-1].tail or "") + text
    else:
        parent.text = (parent.text or "") + text


def _cells(line):
    cells = re.split(r"(?<!\\)\|", line.strip())
    if len(cells) < 2:
        return []
    if not cells[0]:
        cells.pop(0)
    if cells and not cells[-1]:
        cells.pop()
    return [cell.strip() for cell in cells]


def _lift(node):
    """Split its parent around a block, retaining rich text on both sides."""
    parent = node.getparent()
    after = etree.Element(parent.tag, parent.attrib)
    after.text, node.tail = node.tail, None
    for sibling in list(node.itersiblings()):
        after.append(sibling)
    after.tail, parent.tail = parent.tail, None
    parent.addnext(node)
    node.addnext(after)
    if not len(after) and not (after.text or "").strip():
        node.tail = after.tail
        after.getparent().remove(after)
    if not len(parent) and not (parent.text or "").strip():
        parent.getparent().remove(parent)


class _LarkDocument:
    def __init__(self, crops):
        self.root = etree.Element("document")
        self.crops = {crop["id"]: crop for crop in crops}
        self.placed = []
        self.headings = []

    def image(self, parent, crop_id, caption=""):
        crop = self.crops[crop_id]
        label = caption or crop.get("caption") or f"Page {crop['page']}"
        self.placed.append(crop)
        return etree.SubElement(parent, "img", path=f"@./assets/{crop_id}.png",
                                caption=_INVALID_XML.sub("", label))

    def inline(self, parent, text):
        # Keep backticks and TeX out of the emphasis, link and crop grammar.
        atoms = []
        parts = []
        for kind, value in _markdown_tokens(text):
            if kind == "text":
                parts.append(value)
            else:
                parts.append(f"\x00{len(atoms)}\x00")
                if kind == "code":
                    width = len(value) - len(value.lstrip("`"))
                    value = value[width:-width].replace("\n", " ")
                    if value.strip() and value.startswith(" ") and value.endswith(" "):
                        value = value[1:-1]
                atoms.append((kind, value))

        def attribute(value, *, caption=False):
            def expand(match):
                kind, source = atoms[int(match[1])]
                if kind in ("display", "math"):
                    return latex_to_unicode(source) if caption else "$" + source + "$"
                return source
            return re.sub(r"\x00(\d+)\x00", expand, value)

        def write(target, rich):
            pos = 0
            for token in _INLINE.finditer(rich):
                _add_text(target, rich[pos:token.start()])
                pos = token.end()
                if token["atom"]:
                    kind, value = atoms[int(token["index"])]
                    if kind in ("code", "fence"):
                        etree.SubElement(target, "code").text = value
                    else:
                        target.append(etree.fromstring(("<latex>" + latex_for_lark_xml(value) + "</latex>").encode()))
                elif crop_id := token["crop"] or token["figure"]:
                    caption = attribute(token["caption"] or "", caption=True)
                    if crop_id in self.crops:
                        self.image(target, crop_id, caption)
                    else:
                        _add_text(target, caption or token[0])
                elif token["url"]:
                    write(etree.SubElement(target, "a", href=attribute(token["url"])), token["label"])
                elif token["escaped"]:
                    _add_text(target, token["escaped"])
                else:
                    strong = token["strong"] is not None
                    write(etree.SubElement(target, "b" if strong else "em"), token["strong"] if strong else token["em"])
            _add_text(target, rich[pos:])

        write(parent, "".join(parts))

    def table(self, parent, header, lines):
        table = etree.SubElement(parent, "table")
        cols = etree.SubElement(table, "colgroup")
        for _ in header:
            etree.SubElement(cols, "col")
        head = etree.SubElement(table, "thead")
        row = etree.SubElement(head, "tr")
        for value in header:
            cell = etree.SubElement(row, "th", {"background-color": "light-gray"})
            self.inline(etree.SubElement(cell, "p"), value)
        body = etree.SubElement(table, "tbody")
        while lines and (cells := _cells(lines[0])):
            lines.popleft()
            row = etree.SubElement(body, "tr")
            for value in (cells + [""] * len(header))[:len(header)]:
                self.inline(etree.SubElement(etree.SubElement(row, "td"), "p"), value)

    def listing(self, parent, lines):
        first = _ITEM.match(lines[0])
        indent = len(first["indent"])
        ordered = first["mark"][0].isdigit()
        group = etree.SubElement(parent, "ol" if ordered else "ul")
        while lines and (item := _ITEM.match(lines[0])):
            if len(item["indent"]) != indent or item["mark"][0].isdigit() != ordered:
                break
            lines.popleft()
            content = deque([item["text"]])
            while lines:
                if not lines[0].strip():
                    content.append(lines.popleft())
                    continue
                spaces = len(lines[0]) - len(lines[0].lstrip(" "))
                if spaces <= indent:
                    break
                content.append(lines.popleft()[min(spaces, item.start("text")):])
            li = etree.SubElement(group, "li")
            self.blocks(li, content)
            # Lark list text belongs directly in <li>, before any nested list.
            if len(li) and li[0].tag == "p" and not li[0].attrib:
                first = li[0]
                li.remove(first)
                li.text = first.text
                for pos, child in enumerate(list(first)):
                    li.insert(pos, child)

    def blocks(self, parent, lines):
        paragraph = []

        def flush():
            if paragraph:
                self.inline(etree.SubElement(parent, "p"), "\n".join(paragraph))
                paragraph.clear()

        while lines:
            raw = lines.popleft()
            line = raw.strip()
            heading = _HEADING.fullmatch(raw)
            fence = _FENCE.fullmatch(raw)
            header = _cells(line)
            alignment = _cells(lines[0]) if header and lines else []
            table = bool(header and len(header) == len(alignment)
                         and all(re.fullmatch(r":?-+:?", cell) for cell in alignment))
            if line and not (heading or fence or table or line.startswith(">") or line == "$$" or _ITEM.match(raw)):
                paragraph.append(raw.strip())
                continue
            flush()
            if not line:
                continue
            if heading:
                level = len(heading[1])
                while self.headings and self.headings[-1] >= level:
                    self.headings.pop()
                self.headings.append(level)
                self.inline(etree.SubElement(parent, f"h{len(self.headings)}"), heading[2])
            elif fence:
                marker = fence[1]
                closer = re.compile(marker[0] + "{" + str(len(marker)) + ",}")
                content = []
                while lines:
                    source = lines.popleft()
                    if closer.fullmatch(source.strip()):
                        break
                    content.append(source)
                language = fence[2].split()
                pre = etree.SubElement(parent, "pre", {"lang": language[0]} if language else {})
                etree.SubElement(pre, "code").text = "\n".join(content)
            elif line == "$$":
                content = []
                while lines and lines[0].strip() != "$$":
                    content.append(lines.popleft())
                if lines:
                    lines.popleft()
                para = etree.SubElement(parent, "p", align="center")
                expr = latex_for_lark_xml("\n".join(content))
                para.append(etree.fromstring(f"<latex>{expr}</latex>".encode()))
            elif line.startswith(">"):
                quoted = [line[1:].lstrip()]
                while lines and lines[0].lstrip().startswith(">"):
                    quoted.append(lines.popleft().lstrip()[1:].removeprefix(" "))
                if _ALERT.match(quoted[0]) or _SUMMARY.match(quoted[0]):
                    quoted[0] = _ALERT.sub("", quoted[0])
                    quote = etree.SubElement(parent, "callout", {"emoji": "💡", "background-color": "light-blue",
                                                               "border-color": "blue"})
                else:
                    quote = etree.SubElement(parent, "blockquote")
                self.blocks(quote, deque(quoted))
            elif table:
                lines.popleft()
                self.table(parent, header, lines)
            else:
                lines.appendleft(raw)
                self.listing(parent, lines)
        flush()

    def finish_images(self):
        # Images are native blocks. Keep the exact reading order when a marker
        # occurs in the middle of styled text, a paragraph, or a callout.
        for image in self.root.xpath(".//img"):
            while image.getparent().tag in {"b", "em", "a", "p", "callout", "blockquote",
                                           "h1", "h2", "h3", "h4", "h5", "h6"}:
                _lift(image)
        for block in self.root.xpath(".//callout/*[not(self::p or self::ul or self::ol)]"):
            _lift(block)
        anchors = {}
        for block in self.root:
            if block.tag in ("pre", "title"):
                continue
            prose = "".join(block.xpath(".//text()[not(ancestor::code or ancestor::latex)]"))
            for page in _PAGE.findall(prose):
                anchors.setdefault(int(page), block)
        placed = {crop["id"] for crop in self.placed}
        for id_, crop in self.crops.items():
            if id_ not in placed:
                image = self.image(self.root, id_)
                page = crop["page"]
                if page in anchors:
                    anchors[page].addnext(image)
                    anchors[page] = image


def markdown_to_lark_xml(title, markdown, crop_items, library, paper_id, staging_dir) -> tuple[str, list[dict], int]:
    """Return the DocxXML fragment, embedded crops in reading order, and their count."""
    doc = _LarkDocument(crop_items)
    etree.SubElement(doc.root, "title").text = _INVALID_XML.sub("", title)
    markdown = normalize_markdown_math(_INVALID_XML.sub("", markdown))
    lines = deque(markdown.splitlines())
    while lines and not lines[0].strip():
        lines.popleft()
    if lines and (heading := _HEADING.fullmatch(lines[0])) and heading[1] == "#":
        lines.popleft()
    doc.blocks(doc.root, lines)
    doc.finish_images()
    assets = Path(staging_dir) / "assets"
    if doc.crops:
        assets.mkdir(parents=True, exist_ok=True)
    for id_ in doc.crops:
        source = library.png(paper_id, id_)
        try:
            shutil.copyfile(source, assets / (id_ + ".png"))
        except OSError as exc:
            raise HTTPException(500, f"Could not stage selected crop {id_}") from exc
    xml = "\n".join(etree.tostring(block, encoding="unicode") for block in doc.root)
    by_path = {f"@./assets/{key}.png": crop for key, crop in doc.crops.items()}
    embedded = [by_path[path] for path in doc.root.xpath(".//img/@path")]
    return xml, embedded, len(embedded)


def publish_to_feishu(title, markdown, crop_items, parent_node_token, *, library: Library, paper_id):
    with library.paper_lock(paper_id):
        folder = library.folder(paper_id)
        atomic_write(folder / "archive_draft.md", markdown.encode())
        stage_root = folder / "_lark_stage"
        stage_root.mkdir(exist_ok=True)
        try:
            with TemporaryDirectory(dir=stage_root) as tmp:
                stage = Path(tmp)
                xml, _, count = markdown_to_lark_xml(title, markdown, crop_items, library, paper_id, stage)
                content = xml.encode()
                atomic_write(folder / "archive_draft.xml", content)
                atomic_write(stage / "draft.xml", content)
                parent = ["--parent-token", parent_node_token] if parent_node_token else ["--parent-position", "my_library"]
                data = invoke("docs", "+create", "--doc-format", "xml", "--content", "@./draft.xml", *parent, cwd=tmp)
        finally:
            # Each publication owns its TemporaryDirectory, even after a CLI failure.
            if not any(stage_root.iterdir()):
                stage_root.rmdir()
        doc = data.get("document", data) if isinstance(data, dict) else None
        if not isinstance(doc, dict) or not doc.get("document_id") or not doc.get("url"):
            raise HTTPException(502, "Missing document ID or URL in creation response. Check Lark / Feishu before retrying.")
        doc_id, url = doc["document_id"], doc["url"]
        library.archive(paper_id, title, markdown, doc_id, url)
        return {"document_id": doc_id, "url": url, "uploaded_crops": count, "warnings": data.get("warnings", [])}
