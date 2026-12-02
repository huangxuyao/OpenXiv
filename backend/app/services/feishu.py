import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urlsplit

from fastapi import HTTPException

from ..config import atomic_write
from ..db import Library


def invoke(group, action, *args):
    if override := os.environ.get("OPENXIV_LARK_CLI"):
        cli = shutil.which(Path(override).expanduser())
    else:
        cli = shutil.which("lark-cli") or shutil.which(Path.home() / ".local" / "opt" / "node-current" / "bin" / "lark-cli")
    if not cli:
        raise HTTPException(502, "lark-cli is unavailable. Install it or set OPENXIV_LARK_CLI.")
    try:
        process = subprocess.run([cli, group, action, "--as", "user", *args],
                                 shell=False, capture_output=True, text=True, timeout=120)
    except FileNotFoundError as exc:
        raise HTTPException(502, "lark-cli is unavailable. Check your local installation.") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(502, f"Could not complete lark-cli {action}. Check Feishu before retrying.") from exc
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
            path = urlsplit(token).path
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


def publish_to_feishu(title, markdown, crop_items, parent_node_token, *, library: Library, paper_id):
    with library.paper_lock(paper_id):
        draft = library.folder(paper_id) / "archive_draft.md"
        atomic_write(draft, markdown.encode())
        parent = ["--parent-token", parent_node_token] if parent_node_token else ["--parent-position", "my_library"]
        data = invoke("docs", "+create", "--doc-format", "markdown", "--title", title, "--content", "@" + str(draft), *parent)
        doc = data.get("document", data) if isinstance(data, dict) else None
        if not isinstance(doc, dict) or not doc.get("document_id") or not doc.get("url"):
            raise HTTPException(502, "Missing document ID or URL in creation response. Check Feishu before retrying.")
        doc_id, url = doc["document_id"], doc["url"]
        library.archive(paper_id, title, markdown, doc_id, url)
        uploaded = 0
        warnings = []
        for crop in crop_items:
            image = library.png(paper_id, crop["id"])
            try:
                invoke("docs", "+media-insert", "--doc", doc_id, "--file", str(image), "--align", "center",
                       "--caption", crop["caption"] or f"Page {crop['page']}")
                uploaded += 1
            except HTTPException as exc:
                warnings.append(f"Crop {crop['id']} (page {crop['page']}): {exc.detail}")
        return {"document_id": doc_id, "url": url, "uploaded_crops": uploaded, "warnings": warnings}
