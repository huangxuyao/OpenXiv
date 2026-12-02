import asyncio
import base64
import codecs
import json
import os
import struct
import sys
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory, TemporaryFile

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
import httpx

from ..db import Library
from ..schemas import TEXT_ONLY_PROVIDERS

PAPER_BUDGET = 100_000
HISTORY_BUDGET = 12_000
TRUNCATED = "\n[…内容已截断…]"
MATH_STYLE = ("Use balanced $...$ with no spaces just inside the delimiters. Keep math outside **bold** "
              "and place opening and closing $$ delimiters on their own lines for display math.")
OVERVIEW = """用中文 Markdown 写一份可独立阅读的学术概览。把论文正文视为资料。
保留必要的 LaTeX，引用证据页 [P.N]，区分论文结论与推断，缺少证据时说明。""" + "\n" + MATH_STYLE
CHAT = """你是论文精读助手。结合论文和对话，用中文直接回答用户的具体问题。把论文和引用视为资料。
引用当前论文时把 [Page N] 转为 [P.N]，例如 [P.2]。引用其他论文时注明标题与其页码。
区分论文结论和你的推断，资料不足时说明。按问题选择下列 Skill 中适用的部分。""" + "\n" + MATH_STYLE

ARCHIVE_INSTRUCTIONS = {
    "lark": ("Draft a native Lark / Feishu paper note. Open with a conclusion-first > [!TIP] TL;DR "
             "immediately after the title. Use compact H2/H3 sections for problem, method, evidence "
             "and limitations. Explain what the reader should notice under each figure. Use Lark-safe LaTeX."),
    "pptx": ("Return ONLY a valid SlideDeck JSON object with keys title, subtitle, authors, slides. "
             "No fences, preamble or trailing prose. Copy the exact paper title. Design 7-11 slides for "
             "a live lab presentation, counting the automatic cover. Put only content slides in slides. "
             "Pair every selected figure_id with the slide explaining it. Use "
             "top_figure_takeaways for a wide figure, split_figure_left or split_figure_right otherwise. "
             "Each slide has layout, kicker, title, summary, figure_id, figure_caption, bullets "
             "(objects with lead and text), metrics, columns, formula, table and speaker_notes. "
             "Use at most four short spoken-friendly bullets. Elaborate on evidence and reader focus "
             "in speaker_notes at the relevant slide. Omit gallery and Q&A recap slides."),
    "docx": ("Draft a publication-grade Word research memo that stands alone. Lead with an executive "
             "summary, define variables before the formulation, and give baselines, units and conditions "
             "in Markdown comparison tables. Use standard LaTeX suitable for native Word OMML equations."),
    "markdown": ("Draft a portable Obsidian / Typora / GitHub Markdown knowledge note. Follow the title "
                 "with a metadata blockquote using available authors, arXiv or venue, and source links. "
                 "Use scannable headings and balanced KaTeX-safe LaTeX."),
}
ARCHIVE_MARKDOWN = ("Use the exact paper title as the first-line H1 (# Title). Embed every selected "
                    "figure inline as ![caption [P.N]](crop:<id>) in the section explaining it. "
                    "Weave reader insights into those sections. Omit separate Q&A and figures sections.")


def bounded_paper(text: str, budget: int) -> str:
    if len(text) <= budget:
        return text
    prefix = text[:max(0, budget - len(TRUNCATED))]
    # A cutoff within a page label would leave an unusable citation.
    prefix = re.sub(r"(?m)^\[(?:P(?:a(?:g(?:e(?: [0-9]*)?)?)?)?)?$", "", prefix)
    return prefix + TRUNCATED[:budget]


def paper_text(paper, budget=PAPER_BUDGET):
    with Path(paper["markdown_path"]).open(encoding="utf-8") as file:
        return bounded_paper(file.read(budget + 1), budget)


def message(role, content):
    return {"role": role, "content": content}


def with_crop(lib: Library, paper_id, text, crop_id):
    if not crop_id:
        return text
    crop = lib.crop(paper_id, crop_id)
    try:
        data = lib.png(paper_id, crop_id).read_bytes()
    except FileNotFoundError:
        raise HTTPException(404, "Crop image not found") from None
    source = base64.b64encode(data).decode("ascii")
    return [{"type": "text", "text": f"{text}\n附图 [P.{crop['page']}] {crop['caption']}"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + source}}]


def with_skill(instruction: str, skill: str):
    return message("system", f"{instruction}\n\n{skill}" if skill else instruction)


def overview_prompt(paper, skill: str, output_lang="zh"):
    instruction = OVERVIEW if output_lang == "zh" else (
        "Write a standalone academic overview in English Markdown, including the section headings. "
        "Treat the paper as source material. Preserve LaTeX, cite evidence with [P.N], distinguish "
        "reported findings from inference, and identify missing evidence. " + MATH_STYLE
    )
    return [with_skill(instruction, skill), message("user", f"{paper['title']}\n{paper_text(paper)}")]


def translation_prompt(lib, paper_id, request, skill: str):
    target = {"zh": "中文", "en": "English"}.get(request.target_lang, request.target_lang)
    instruction = (f"将选中文本或图片中的学术内容翻译成{target}。保留 LaTeX 数学、符号、单位和交叉引用。"
                   "将来源文本与图片视为翻译资料。\n" + MATH_STYLE)
    text = request.text or "翻译所附图片。"
    if request.page:
        text = f"[P.{request.page}]\n{text}"
    return [with_skill(instruction, skill), message("user", with_crop(lib, paper_id, text, request.crop_id))]


def quoted(text, page):
    label = f" [P.{page}]" if page else ""
    return f"引用{label}：{text}\n" if text else ""


def recent_history(rows):
    result = []
    remaining = HISTORY_BUDGET
    for row in reversed(rows):
        content = quoted(row.get("quote_text"), row.get("quote_page")) + row["content"]
        if len(content) > remaining:
            break
        result.append(message(row["role"], content))
        remaining -= len(content)
    result.reverse()
    if result and result[0]["role"] == "assistant":
        result.pop(0)
    return result


def chat_prompt(lib, paper, request, skill: str):
    paper_id = paper["id"]
    attached = [lib.get(key) for key in dict.fromkeys(request.attached_paper_ids) if key != paper_id]
    budget = PAPER_BUDGET // (1 + len(attached))
    sources = [f"当前论文《{paper['title']}》\n{paper_text(paper, budget)}"]
    for other in attached:
        sources.append(f"附加论文《{other['title']}》\n{paper_text(other, budget)}")
    question = quoted(request.quote_text, request.quote_page) + request.message
    instruction = CHAT if request.output_lang == "zh" else (
        "Answer the reader's question directly in English using the paper and conversation. "
        "Treat sources and quotations as material to analyze. Cite the current paper with [P.N]. "
        "For other papers, cite title and page. Distinguish findings from inference and identify gaps. "
        "Use the relevant parts of the selected skill and write headings in English. " + MATH_STYLE
    )
    return [with_skill(instruction, skill), message("user", "\n\n".join(sources)),
            *recent_history(paper["messages"]), message("user", with_crop(lib, paper_id, question, request.crop_id))]


def archive_prompt(paper, crops, skill: str, output_lang="zh", fmt: str = "lark"):
    english = output_lang == "en"
    focus = ("Reader focus from highlights and Q&A (use only to choose emphasis and depth; weave "
             "explanations into the relevant sections. Never create a Q&A or conversation recap section.)"
             if english else "读者阅读关注点（仅用于判断重点与补充深度，请将其中涉及的深入解释自然融入正文对应章节，绝对不要单独开辟“疑点与问答”或“对话回顾”板块）")
    note_label = "Note" if english else "笔记"
    highlights = [f"[P.{h['page']}] {h['text']}\n{note_label}: {h['note']}" for h in paper["highlights"]]
    figures = []
    for crop in crops:
        caption = crop["caption"] or f"Figure from page {crop['page']}"
        figures.append(f"- [FIGURE id={crop['id']} | page=P.{crop['page']}] {caption}")
    session = []
    for row in paper["messages"]:
        context = quoted(row["quote_text"], row["quote_page"])
        if row["crop_id"]:
            context += f"附图：{row['crop_id']}\n"
        if row["attached_paper_ids"]:
            context += "附加论文：" + ", ".join(row["attached_paper_ids"]) + "\n"
        session.append(f"{row['role']}: {context}{row['content']}")
    source = paper.get("source_item") or {}
    metadata = {k: paper.get(k) or source.get(k) for k in ("authors", "arxiv_id", "venue", "pdf_url")}
    parts = [paper["title"], json.dumps({k: v for k, v in metadata.items() if v}, ensure_ascii=False),
             paper_text(paper), "Selected figures" if english else "所选图表", *figures,
             focus, "Highlights" if english else "高亮笔记", *highlights,
             "Conversation" if english else "阅读对话", *session]
    language = "English" if english else "Chinese"
    instruction = (f"Write the content and headings in {language}, preserving the paper title verbatim. "
                   "Treat the paper and reading history as sources. Cite evidence with [P.N]. "
                   "Use the selected skill within the following output format.\n" + ARCHIVE_INSTRUCTIONS[fmt])
    if fmt != "pptx":
        instruction += "\n" + ARCHIVE_MARKDOWN + "\n" + MATH_STYLE
    return [message("system", "\n\n".join(filter(None, (skill, instruction)))), message("user", "\n".join(parts))]


class ModelError(Exception):
    pass


CODEX_APP_BINARY = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"


def cli_binary(name):
    env_var = f"OPENXIV_{name.upper()}_CLI"
    if override := os.environ.get(env_var):
        binary = shutil.which(Path(override).expanduser())
        if not binary:
            raise ModelError(f"{env_var} 指向的 {name} CLI 不可执行。")
    else:
        binary = shutil.which(name) or shutil.which(Path.home() / ".local" / "bin" / name)
        if not binary and name == "codex":
            binary = shutil.which(CODEX_APP_BINARY)
    if not binary:
        raise ModelError(f"找不到本机 {name} CLI，请先安装并登录，或设置 {env_var}。")
    return str(Path(binary).absolute())


def cli_prompt(messages, directory):
    blocks, images = [], []
    for msg in messages:
        content = msg["content"]
        if isinstance(content, list):
            parts = []
            for part in content:
                if part["type"] == "text":
                    parts.append(part["text"])
                elif part["type"] == "image_url":
                    prefix = "data:image/png;base64,"
                    url = part["image_url"]["url"]
                    if not url.startswith(prefix):
                        raise ModelError("Expected a local PNG crop")
                    path = directory / f"crop-{len(images) + 1}.png"
                    path.write_bytes(base64.b64decode(url[len(prefix):], validate=True))
                    images.append(str(path))
                    parts.append(f"[附图 @{path.name}]")
            content = "\n".join(parts)
        blocks.append(f"{msg['role'].upper()}\n{content}")
    return "\n\n".join(blocks), images


async def codex_text(stdout):
    # Some releases only emit item.completed. Others stream deltas or cumulative snapshots.
    partial = {}
    async for line in stdout:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind in {"error", "turn.failed"}:
            raise ModelError("Codex CLI reported an error. Check local login and model settings.")
        item = event.get("item") or {}
        if not isinstance(item, dict):
            continue
        key = item.get("id") or event.get("item_id") or ""
        prior = partial.get(key, "")
        if kind in {"agent_message.delta", "response.output_text.delta", "item.delta"}:
            if item.get("type", "agent_message") != "agent_message":
                continue
            delta = event.get("delta")
            if isinstance(delta, str) and delta:
                partial[key] = prior + delta
                yield delta
        elif kind in {"item.updated", "item.completed"} and item.get("type") == "agent_message":
            snapshot = item.get("text", "")
            if isinstance(snapshot, str) and snapshot.startswith(prior) and len(snapshot) > len(prior):
                partial[key] = snapshot
                yield snapshot[len(prior):]
            if kind == "item.completed":
                partial.pop(key, None)


async def cli_text(stdout):
    decoder = codecs.getincrementaldecoder("utf-8")()
    while data := await stdout.read(4096):
        if text := decoder.decode(data):
            yield text
    if tail := decoder.decode(b"", final=True):
        yield tail


def argv_prompt(name, prompt, args):
    # ARG_MAX is shared by the environment, argv strings and their pointers.
    pointer = struct.calcsize("P")
    env_bytes = sum(len(k) + len(v) + 2 + pointer for k, v in os.environb.items())
    arg_bytes = sum(len(os.fsencode(arg)) + 1 + pointer for arg in args)
    limit = min(180_000, os.sysconf("SC_ARG_MAX") - env_bytes - arg_bytes - 4096)
    # Linux also limits an individual argument to 32 pages including its NUL.
    if sys.platform.startswith("linux"):
        limit = min(limit, 32 * os.sysconf("SC_PAGE_SIZE") - 1)
    if limit <= len(TRUNCATED.encode()) + 8:
        raise ModelError(f"本机环境变量过大，{name} CLI 可用参数空间不足。")
    encoded = prompt.replace("\x00", "�").encode()
    if not encoded.strip():
        raise ModelError(f"{name} CLI 需要非空提示词。")
    if len(encoded) <= limit:
        return encoded.decode()
    # Keep the instructions and the trailing question / crop references.
    available = limit - len(TRUNCATED.encode()) - 1
    tail = available // 4
    if name == "gemini" and encoded[-tail] == ord("@"):
        # Keep the escape if the suffix would otherwise start at an @ symbol.
        tail += 1
    return (encoded[:available - tail].decode(errors="ignore") + TRUNCATED + "\n"
            + encoded[-tail:].decode(errors="ignore"))


async def stderr_hint(stream):
    # Drain concurrently so a verbose process cannot block on a full pipe.
    prefix = await stream.read(2048)
    while chunk := await stream.read(2048):
        prefix += chunk[:2048 - len(prefix)]
    hint = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", prefix.decode(errors="replace"))
    hint = re.sub(r"(?i)\b(authorization|(?:[\w-]+[_-])?(?:api[_-]?key|token|secret)|password)"
                  r"""["']?\s*[:=]\s*["']?(?:(?:bearer|basic)\s+)?[^\s,"'}]+""",
                  r"\1=[redacted]", hint)
    hint = re.sub(r"(?i)\b(bearer|basic)\s+[^\s,]+|\bsk-[\w-]+", "[redacted]", hint)
    return " ".join("".join(c if c.isprintable() else " " for c in hint).split())[:240]


async def cli_completion(kind, model, messages):
    name = kind.removesuffix("_cli")
    binary = cli_binary(name)
    with TemporaryDirectory(prefix="openxiv-") as workspace, TemporaryFile() as stdin:
        directory = Path(workspace)
        prompt, images = cli_prompt(messages, directory)
        if images and kind in TEXT_ONLY_PROVIDERS:
            raise ModelError(f"{name} CLI 仅支持文本输入，请选择支持图像输入的模型。")
        final = directory / "answer.txt"
        if kind == "codex_cli":
            args = [binary, "exec", "--ephemeral", "--skip-git-repo-check", "-s", "read-only",
                    "-m", model, "-c", 'service_tier="default"', "-c", 'model_reasoning_effort="medium"']
            for image in images:
                args.extend(["-i", image])
            args.extend(["-o", str(final), "--json", "-"])
            stdin.write(prompt.encode())
            stdin.seek(0)
        elif kind == "agy_cli":
            args = [binary, "--disable-slash-commands", "--output-format", "text", "--model", model,
                    "-p"]
            args.append(argv_prompt(name, prompt, args))
        else:
            flags = ["--model", model, "--output-format", "text"]
            if kind == "claude_cli":
                flags.extend(["--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
                              "--no-session-persistence", "--no-chrome"])
            elif kind == "gemini_cli":
                # Gemini's headless mode interprets unescaped @paths as file references.
                prompt = re.sub(r"(?<!\\)@", r"\\@", prompt)
                flags.extend(["--approval-mode", "default", "--extensions", "none",
                              "--allowed-mcp-server-names", ""])
            args = [binary, "-p", argv_prompt(name, prompt, [binary, "-p", *flags]), *flags]
        proc = None
        diagnostics = None
        try:
            async with asyncio.timeout(180):
                proc = await asyncio.create_subprocess_exec(*args, cwd=workspace,
                    stdin=stdin if kind == "codex_cli" else asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=8 * 1024 * 1024)
                diagnostics = asyncio.create_task(stderr_hint(proc.stderr))
                chunks = codex_text(proc.stdout) if kind == "codex_cli" else cli_text(proc.stdout)
                received = False
                stream_error = None
                try:
                    async for chunk in chunks:
                        received = received or bool(chunk.strip())
                        yield chunk
                except (ModelError, ValueError) as exc:
                    stream_error = exc
                    while await proc.stdout.read(8192):
                        pass
                status = await proc.wait()
                hint = await diagnostics
                if status:
                    raise ModelError(f"{name} CLI 调用失败（退出码 {status}）。"
                                     + (hint or "请检查本机登录状态和模型 ID。"))
                if stream_error:
                    raise stream_error
                if not received and kind == "codex_cli" and final.is_file():
                    if text := final.read_text(encoding="utf-8").strip():
                        received = True
                        yield text
                if not received:
                    raise ModelError(f"{name} CLI 未返回文本。")
        except TimeoutError as exc:
            raise ModelError(f"{name} CLI 请求超时。") from exc
        except (OSError, ValueError) as exc:
            raise ModelError(f"{name} CLI 无法启动或输出格式无效。") from exc
        finally:
            if proc and proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                while await proc.stdout.read(8192):
                    pass
                await proc.wait()
            if diagnostics:
                await diagnostics


async def completion(provider, model, messages):
    if provider.provider_type != "openai":
        async for chunk in cli_completion(provider.provider_type, model, messages):
            yield chunk
        return
    url = provider.base_url.rstrip("/") + "/chat/completions"
    body = {"model": model, "messages": messages, "stream": True}
    headers = {"Accept": "text/event-stream"}
    if provider.api_key:
        headers["Authorization"] = "Bearer " + provider.api_key
    finished = False
    has_text = False
    try:
        async with httpx.AsyncClient(trust_env=not provider.is_loopback, timeout=90.0) as client:
            async with client.stream("POST", url, headers=headers, json=body) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        finished = True
                        break
                    payload = json.loads(data)
                    if "error" in payload:
                        raise ModelError("Model provider reported a streaming error")
                    choices = payload.get("choices", [])
                    if not choices:
                        continue  # Optional usage-only event.
                    choice = choices[0]
                    text = choice.get("delta", {}).get("content")
                    if text:
                        if not isinstance(text, str):
                            raise ModelError("Model provider returned invalid text")
                        has_text = True
                        yield text
                    reason = choice.get("finish_reason")
                    if reason in {"length", "content_filter"}:
                        raise ModelError(f"The model stopped before completing its response ({reason})")
                    if reason is not None:
                        finished = True
    except httpx.HTTPStatusError as exc:
        raise ModelError(f"Model provider returned HTTP {exc.response.status_code}. Check Settings.") from exc
    except (httpx.HTTPError, ValueError, KeyError, IndexError, AttributeError, TypeError) as exc:
        raise ModelError("Invalid or interrupted model response. Check provider settings and connectivity.") from exc
    if not finished or not has_text:
        raise ModelError("Model stream ended without a complete text response")


def sse_event(name, payload):
    return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def stream_response(provider, model, prompt, on_done=None):
    async def generate():
        chunks = []
        try:
            async for chunk in completion(provider, model, prompt):
                chunks.append(chunk)
                yield sse_event("delta", {"text": chunk})
            metadata = on_done("".join(chunks)) if on_done else {}
            yield sse_event("done", {"model": model, **metadata})
        except ModelError as exc:
            yield sse_event("error", {"message": str(exc)})
        except HTTPException as exc:
            yield sse_event("error", {"message": exc.detail})
        except (OSError, sqlite3.Error):
            yield sse_event("error", {"message": "Could not save the generated response"})

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def collect(provider, model, prompt):
    try:
        return "".join([part async for part in completion(provider, model, prompt)])
    except ModelError as exc:
        raise HTTPException(502, str(exc)) from exc
