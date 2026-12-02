"""Math representations shared by the reader, Lark, and Office exporters."""

from __future__ import annotations

import re
from unicodedata import category
from xml.sax.saxutils import escape

from lxml import etree
from latex2mathml import converter
from latex2mathml.symbols_parser import convert_symbol
import mathml2omml


_SIZING = re.compile(r"\\(?:[bB]igg?[lr]|left|right)(?![A-Za-z])")
_OFFICE_MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def sanitize_latex(expr: str) -> str:
    expr = re.sub(r"[^\S\n]*\n\s*", " ", expr.strip().replace("−", "-"))
    # A preceding pair of backslashes is a row break, not a percent escape.
    expr = re.sub(r"(?<!\\)((?:\\\\)*)%", r"\1\\%", expr)
    stack, replacements = [], {}
    for match in _SIZING.finditer(expr):
        if match[0].endswith(("l", "left")):
            stack.append(match.start())
        elif stack:
            replacements[stack.pop()] = r"\left"
            replacements[match.start()] = r"\right"
    return _SIZING.sub(lambda m: replacements.get(m.start(), ""), expr)


_CONTAINER_PREFIX = r"^[ \t]*(?:>[ \t]*)*(?:(?:[-+*]|\d+[.)])[ \t]+)?"
_FENCE = re.compile(_CONTAINER_PREFIX + r"(?P<mark>`{3,}|~{3,})(?P<info>[^\n]*)$", re.M)
_SPECIAL = re.compile(_CONTAINER_PREFIX + r"(?:`{3,}|~{3,})|`+|\\[\[(]|\\.|\$\$?", re.M)
_DOLLAR_END = re.compile(r"\\.|\$+|`|\n[ \t]*\n")
_PRICE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_MATH_SIGNS = re.compile(r"[*+=/^_<>×±\\]|\d\s*-\s*\d")


def _inline_end(text, start):
    """A currency opener must not consume the next price or a later formula."""
    for match in _DOLLAR_END.finditer(text, start):
        if match[0].startswith("\\"):
            continue
        if match[0] != "$":
            return None
        body = text[start:match.start()]
        following = text[match.end():match.end() + 1]
        if not body.strip() or following.isdigit():
            return None
        amount = _PRICE.match(body)
        if amount and not _MATH_SIGNS.search(body):
            rest = body[amount.end():]
            if rest.strip() and not re.fullmatch(r"[A-Za-z](?:[\d.]+)?", rest.rstrip()):
                return None
            if rest and rest.isspace() and re.match(r"[^$\n]*\$", text[match.end():]):
                return None
        return match.end()
    return None


def _markdown_tokens(text):
    """Yield prose, opaque code (including fences), and unwrapped math."""
    cursor = plain = 0
    while match := _SPECIAL.search(text, cursor):
        start, cursor = match.span()
        token = match[0]
        kind, value = "", ""
        fence = _FENCE.match(text, start)
        if fence and (fence["mark"][0] != "`" or "`" not in fence["info"]):
            marker = fence["mark"]
            closer = re.compile(r"(?m)^[ \t]*(?:>[ \t]*)*" + marker[0] + "{"
                                + str(len(marker)) + r",}[ \t]*\r?$")
            end = closer.search(text, fence.end())
            cursor = end.end() if end else len(text)
            kind, value = "fence", text[start:cursor]
        elif token.startswith("`"):
            close = re.search(r"(?<!`)" + token + r"(?!`)|\n[ \t]*\n", text[cursor:])
            if close and close[0] == token:
                cursor += close.end()
                kind, value = "code", text[start:cursor]
        elif token in (r"\(", r"\[", "$$"):
            closing = {r"\(": r"\)", r"\[": r"\]", "$$": "$$"}[token]
            boundary = re.compile(re.escape(closing) + r"|\\.|\n[ \t]*\n|`")
            for end in boundary.finditer(text, cursor):
                if end[0] == closing:
                    kind = "math" if token == r"\(" else "display"
                    value, cursor = text[cursor:end.start()], end.end()
                    break
                if not end[0].startswith("\\"):
                    break
        elif token == "$":
            end = _inline_end(text, cursor)
            if end is not None:
                kind, value, cursor = "math", text[cursor:end - 1], end
        if kind:
            if plain < start:
                yield "text", text[plain:start]
            yield kind, value
            plain = cursor
    if plain < len(text):
        yield "text", text[plain:]


def _emphasize_words(text):
    # Keep boundary punctuation outside emphasis (especially full-width brackets).
    start, end = 0, len(text)
    while start < end and (text[start].isspace() or category(text[start]).startswith("P")):
        start += 1
    while end > start and (text[end - 1].isspace() or category(text[end - 1]).startswith("P")):
        end -= 1
    if start == end:
        return text
    return text[:start] + "**" + text[start:end] + "**" + text[end:]


def normalize_markdown_math(markdown: str) -> str:
    # Placeholders keep the Markdown rewrites out of both code and TeX source.
    marker = "\x00"
    while marker in markdown:
        marker += "\x00"
    atoms = []

    def store(kind, value):
        atoms.append(value)
        return f"{marker}{kind}{len(atoms) - 1}{marker}"

    pieces = []
    for kind, value in _markdown_tokens(markdown):
        if kind == "text":
            pieces.append(value)
        elif kind == "math":
            pieces.append(store("m", "$" + sanitize_latex(value) + "$"))
        elif kind == "display":
            pieces.append(store("d", "$$\n" + sanitize_latex(value) + "\n$$"))
        else:
            pieces.append(store("c" if kind == "code" else "f", value))
    masked = "".join(pieces)
    math_token = re.compile(f"({marker}m[0-9]+{marker})")

    def repair_bold(match):
        parts = math_token.split(match[1])
        if len(parts) == 1:
            return match[0]
        return "".join(_emphasize_words(part) if i % 2 == 0 else part for i, part in enumerate(parts))

    masked = re.sub(r"(?<![\\*])\*\*(?!\*)([^\n]*?)\*\*(?!\*)", repair_bold, masked)
    # Isolate display math at the document level, including after list text.
    display = f"{marker}d[0-9]+{marker}"
    masked = re.sub(r"(?m)^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?=" + display + ")", "", masked)
    masked = re.sub(r"\s*(" + display + r")[ \t]*(?:\r?\n[ \t]*(?=\r?\n))*\r?\n?",
                    r"\n\n\1\n\n", masked)
    return re.sub(f"{marker}[mdcf]([0-9]+){marker}", lambda m: atoms[int(m[1])], masked)


_LARK_MACROS = {"sqcup": "cup", "operatorname": "mathrm", "tfrac": "frac", "dfrac": "frac"}


def latex_for_lark_xml(expr: str) -> str:
    cleaned = re.sub(r"\\([A-Za-z]+)", lambda m: "\\" + _LARK_MACROS.get(m[1], m[1]), sanitize_latex(expr))
    return escape(cleaned)


_SUPER = dict(zip("0123456789rnit+-", "⁰¹²³⁴⁵⁶⁷⁸⁹ʳⁿⁱᵗ⁺⁻"))
_SUB = dict(zip("0123456789aehijklmnoprstuvx+-", "₀₁₂₃₄₅₆₇₈₉ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ₊₋"))
_STYLES = {"mathrm", "text", "mathcal", "mathbf", "operatorname", "mathit", "mathsf", "mathbb"}
_PLAIN = {"left": "", "right": "", "quad": " ", "qquad": " ", ",": " ", "!": "",
          ";": " ", ":": " ", " ": " ", "times": "×", "cdot": "·", "sqcup": "∪",
          "to": "→", "ne": "≠", "le": "≤", "ge": "≥", "\\": " "}


def latex_to_unicode(expr: str) -> str:
    tokens = re.findall(r"\\(?:[A-Za-z]+|.)|.", sanitize_latex(expr))
    pos = 0

    def argument():
        nonlocal pos
        while pos < len(tokens) and tokens[pos].isspace():
            pos += 1
        return atom() if pos < len(tokens) else ""

    def atom():
        nonlocal pos
        token = tokens[pos]
        pos += 1
        if token == "{":
            value = []
            while pos < len(tokens) and tokens[pos] != "}":
                value.append(atom())
            if pos < len(tokens):
                pos += 1
            return "".join(value)
        if token == "}":
            return ""
        if token in ("^", "_"):
            value = argument()
            alphabet = _SUPER if token == "^" else _SUB
            if all(c in alphabet for c in value):
                return "".join(alphabet[c] for c in value)
            return token + (f"({value})" if len(value) > 1 else value)
        if not token.startswith("\\"):
            return token
        name = token[1:]
        if name in _STYLES:
            return argument()
        if name in ("frac", "tfrac", "dfrac"):
            terms = [argument(), argument()]
            return "/".join(f"({s})" if re.search(r".\s*[+−/-]", s) else s for s in terms)
        if name in _PLAIN:
            return _PLAIN[name]
        symbol = convert_symbol(token)
        return chr(int(symbol, 16)) if symbol else name

    output = []
    while pos < len(tokens):
        output.append(atom())
    return re.sub(r"\s+", " ", "".join(output)).strip()


def latex_to_omml_xml(expr: str, *, display: bool = False) -> str | None:
    try:
        math = mathml2omml.convert(converter.convert(sanitize_latex(expr)))
        if display:
            return f'<m:oMathPara xmlns:m="{_OFFICE_MATH}">{math}</m:oMathPara>'
        return math.replace("<m:oMath>", f'<m:oMath xmlns:m="{_OFFICE_MATH}">', 1)
    except Exception:
        return None


def latex_to_omml_element(expr: str, *, display: bool = False) -> etree._Element | None:
    xml = latex_to_omml_xml(expr, display=display)
    try:
        return etree.fromstring(xml.encode()) if xml else None
    except (ValueError, etree.XMLSyntaxError):
        return None
