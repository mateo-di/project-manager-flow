"""Safe, inert reading view for explicit Markdown plans (no raw HTML or active links)."""

from __future__ import annotations

import html
import re

MAX_EXCERPT = 150
MAX_OUTLINE = 60
MAX_OPEN_CODE_LINES = 12
MAX_INLINE_CHARS = 3000
MAX_PLAIN_CHARS = 2000
MAX_READING_CHARS = 256 * 1024
MAX_READING_LINES = 8000
MAX_PREVIEW_BLOCKS = 2000
MAX_TABLE_COLS = 16
MAX_TABLE_ROWS = 120
MAX_TABLE_CELLS = 480
MAX_TABLE_LINE_CHARS = 4096
MAX_TABLE_LABEL_CHARS = 40
MAX_LEAD = 320
MAX_LEAD_SCAN_CHARS = 64 * 1024

FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
HR_RE = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
LIST_RE = re.compile(r"^([ \t]*)([-+*]|\d{1,9}[.)])[ \t]+(.*)$")
TABLE_SEP_RE = re.compile(
    r"^\s*\|?\s*:?-{1,}:?\s*(?:\|\s*:?-{1,}:?\s*)+\|?\s*$"
)
NAV_SKIP_RE = re.compile(r"\b(ejemplos?|examples?|metadatos?|metadata)\b", re.IGNORECASE)
PREFERRED_LEAD_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*[.)]?\s*)?(resumen|resultado(?:es)? esperado(?:s)?|objetivo(?:s)?|problema)\b",
    re.IGNORECASE,
)
CODE_TOKEN_RE = re.compile(r"(`+)(.+?)\1", re.DOTALL)
CODE_TOKEN_NUM_RE = re.compile(r"\x00(\d+)\x00")
LINK_TOKEN_NUM_RE = re.compile(r"\x00l(\d+)\x00")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\n]+)\)")
BOLD_STAR_RE = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
BOLD_UNDER_RE = re.compile(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)")
EM_STAR_RE = re.compile(r"(?<!\*)\*(?=\S)([^*\n]+?)(?<=\S)\*(?!\*)")
EM_UNDER_RE = re.compile(r"(?<!\w)_(?=\S)([^_\n]+?)(?<=\S)_(?!\w)")
STRIKE_RE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def _clean_heading(raw: str) -> str:
    text = (raw or "").strip()
    match = re.search(r"(?:^|\s)#+$", text)
    if match:
        text = text[: match.start()].rstrip()
    return text


def _split_row(line: str) -> list[str]:
    line = line.strip().removeprefix("|")
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [cell.replace("\\|", "|").strip() for cell in cells]


def _inline(text: str) -> str:
    if len(text) > MAX_INLINE_CHARS:
        return esc(text)
    plain = esc(text)
    code_spans: list[str] = []

    def keep_code(match: re.Match) -> str:
        code_spans.append(match.group(2))
        return f"\x00{len(code_spans) - 1}\x00"

    plain = CODE_TOKEN_RE.sub(keep_code, plain)

    def render_link(match: re.Match) -> str:
        target = re.sub(r"\s+&quot;.*&quot;$", "", match.group(2).strip())
        return (
            f'<span class="md-link">{match.group(1)}</span> '
            f'<span class="md-url">({target})</span>'
        )

    plain = LINK_RE.sub(render_link, plain)
    plain = BOLD_STAR_RE.sub(r"<strong>\1</strong>", plain)
    plain = BOLD_UNDER_RE.sub(r"<strong>\1</strong>", plain)
    plain = EM_STAR_RE.sub(r"<em>\1</em>", plain)
    plain = STRIKE_RE.sub(r"<del>\1</del>", plain)
    if code_spans:
        def restore_code(match: re.Match) -> str:
            index = int(match.group(1))
            if index >= len(code_spans):
                return match.group(0)
            return f"<code>{code_spans[index]}</code>"

        plain = CODE_TOKEN_NUM_RE.sub(restore_code, plain)
    return plain


def _strip_emphasis(text: str) -> str:
    text = BOLD_STAR_RE.sub(r"\1", text)
    text = BOLD_UNDER_RE.sub(r"\1", text)
    text = EM_STAR_RE.sub(r"\1", text)
    text = EM_UNDER_RE.sub(r"\1", text)
    text = STRIKE_RE.sub(r"\1", text)
    return text


def _plain_text(text: str) -> str:
    if len(text) > MAX_PLAIN_CHARS:
        text = text[:MAX_PLAIN_CHARS]
    code_spans: list[str] = []
    link_spans: list[str] = []

    def keep_code(match: re.Match) -> str:
        code_spans.append(match.group(2))
        return f"\x00{len(code_spans) - 1}\x00"

    def restore_code(match: re.Match) -> str:
        index = int(match.group(1))
        return code_spans[index] if index < len(code_spans) else match.group(0)

    def keep_link(match: re.Match) -> str:
        link_spans.append(match.group(1))
        return f"\x00l{len(link_spans) - 1}\x00"

    def restore_link(match: re.Match) -> str:
        index = int(match.group(1))
        if index >= len(link_spans):
            return match.group(0)
        return _strip_emphasis(link_spans[index])

    plain = CODE_TOKEN_RE.sub(keep_code, text)
    plain = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", plain)
    plain = re.sub(r"\[([^\]]+)\]\([^)]*\)", keep_link, plain)
    plain = _strip_emphasis(plain)
    plain = LINK_TOKEN_NUM_RE.sub(restore_link, plain)
    plain = CODE_TOKEN_NUM_RE.sub(restore_code, plain)
    return re.sub(r"\s+", " ", plain).strip()


def _normalize_lines(text: str) -> list[str]:
    return (
        text.removeprefix("\ufeff")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .split("\n")
    )


def _starts_block(lines: list[str], index: int) -> bool:
    line = lines[index].rstrip("\r")
    stripped = line.strip()
    if not stripped:
        return True
    if FENCE_RE.match(line) or HEADING_RE.match(line) or HR_RE.match(line):
        return True
    if line.lstrip().startswith(">") or line.lstrip().startswith("<!--"):
        return True
    if LIST_RE.match(line):
        return True
    return (
        "|" in line
        and index + 1 < len(lines)
        and bool(TABLE_SEP_RE.match(lines[index + 1].rstrip("\r").strip()))
    )


def _parse_blocks(lines: list[str]) -> list[dict]:
    if lines and lines[0].startswith("\ufeff"):
        lines = [lines[0][1:], *lines[1:]]
    total = len(lines)
    index = 0
    if total and lines[0].strip() == "---":
        close = 1
        while close < total and lines[close].strip() not in {"---", "..."}:
            close += 1
        if close < total:
            index = close + 1

    blocks: list[dict] = []
    while index < total:
        raw = lines[index].rstrip("\r")
        stripped = raw.strip()
        if not stripped:
            index += 1
            continue

        indent = len(raw) - len(raw.lstrip(" \t"))
        if raw.lstrip().startswith("<!--") and indent <= 3:
            rest = raw
            while "-->" not in rest and index + 1 < total:
                index += 1
                rest = lines[index].rstrip("\r")
            index += 1
            continue

        if raw.startswith(("\t", "    ")):
            body = []
            while index < total:
                candidate = lines[index].rstrip("\r")
                if not candidate.strip():
                    break
                if candidate.startswith("\t"):
                    body.append(candidate[1:])
                elif candidate.startswith("    "):
                    body.append(candidate[4:])
                else:
                    break
                index += 1
            blocks.append({"type": "code", "info": "", "text": "\n".join(body)})
            continue

        fence = FENCE_RE.match(raw)
        if fence:
            marker, info = fence.group(1), fence.group(2).strip()
            char, length = marker[0], len(marker)
            closing = re.compile(rf"^ {{0,3}}{re.escape(char)}{{{length},}}[ \t]*$")
            body: list[str] = []
            index += 1
            while index < total:
                candidate = lines[index].rstrip("\r")
                index += 1
                if closing.match(candidate):
                    break
                body.append(candidate)
            if info.lower() == "pm-flow":
                continue
            blocks.append({"type": "code", "info": info, "text": "\n".join(body)})
            continue

        heading = HEADING_RE.match(raw)
        if heading:
            text = _clean_heading(heading.group(2) or "")
            if text:
                blocks.append({"type": "heading", "level": len(heading.group(1)), "text": text})
            index += 1
            continue

        if HR_RE.match(raw):
            blocks.append({"type": "hr"})
            index += 1
            continue

        if "|" in raw and index + 1 < total and len(raw) <= MAX_TABLE_LINE_CHARS:
            separator = lines[index + 1].rstrip("\r").strip()
            if (
                len(separator) <= MAX_TABLE_LINE_CHARS
                and raw.count("|") <= MAX_TABLE_COLS
                and separator.count("|") <= MAX_TABLE_COLS
                and TABLE_SEP_RE.match(separator)
            ):
                header = _split_row(raw)
                index += 2
                rows = []
                cell_count = len(header)
                truncated = False
                while index < total:
                    candidate = lines[index].rstrip("\r")
                    if not candidate.strip() or "|" not in candidate:
                        break
                    if (
                        len(candidate) > MAX_TABLE_LINE_CHARS
                        or candidate.count("|") > MAX_TABLE_COLS
                        or len(rows) >= MAX_TABLE_ROWS
                    ):
                        truncated = True
                        break
                    row = _split_row(candidate)
                    if cell_count + len(row) > MAX_TABLE_CELLS:
                        truncated = True
                        break
                    rows.append(row)
                    cell_count += len(row)
                    index += 1
                blocks.append({
                    "type": "table",
                    "header": header,
                    "rows": rows,
                    "truncated": truncated,
                })
                continue

        if raw.lstrip().startswith(">"):
            quote = []
            while index < total:
                candidate = lines[index].rstrip("\r").lstrip()
                if not candidate.startswith(">"):
                    break
                content = candidate.removeprefix(">").removeprefix(" ")
                quote.append(content)
                index += 1
            blocks.append({"type": "quote", "text": "\n".join(quote)})
            continue

        item = LIST_RE.match(raw)
        if item:
            ordered = item.group(2)[0].isdigit()
            base_indent = len(item.group(1).expandtabs(4))
            items: list[str] = []
            while index < total:
                candidate = lines[index].rstrip("\r")
                if not candidate.strip():
                    break
                match = LIST_RE.match(candidate)
                if match:
                    items.append(match.group(3).strip())
                    index += 1
                    continue
                current_indent = len(candidate) - len(candidate.lstrip(" \t"))
                if items and (
                    candidate.startswith("\t") or current_indent >= base_indent + 2
                ):
                    items[-1] = f"{items[-1]} {candidate.strip()}"
                    index += 1
                    continue
                break
            blocks.append({"type": "list", "ordered": ordered, "items": items})
            continue

        paragraph = [stripped]
        index += 1
        while index < total:
            candidate = lines[index].rstrip("\r")
            if not candidate.strip() or _starts_block(lines, index):
                break
            paragraph.append(candidate.strip())
            index += 1
        blocks.append({"type": "paragraph", "text": " ".join(paragraph)})
    return blocks


def _block_plain_text(block: dict) -> str:
    kind = block["type"]
    if kind in {"paragraph", "quote"}:
        raw = block["text"]
    elif kind == "list":
        raw = " ".join(block["items"])
    else:
        return ""
    return _plain_text(raw)


def _excerpt(blocks: list[dict]) -> str:
    for block in blocks:
        if block["type"] not in {"paragraph", "quote", "list"}:
            continue
        text = _block_plain_text(block)
        if not text:
            continue
        if len(text) > MAX_EXCERPT:
            return text[: MAX_EXCERPT - 1].rstrip() + "…"
        return text
    return ""


def _render_blocks(blocks: list[dict]) -> str:
    parts: list[str] = []
    for block in blocks:
        kind = block["type"]
        if kind == "paragraph":
            parts.append(f'<p>{_inline(block["text"])}</p>')
        elif kind == "code":
            lines = block["text"].split("\n")
            open_attr = " open" if len(lines) <= MAX_OPEN_CODE_LINES else ""
            info = block["info"]
            label = f"Bloque de código — {esc(info[:80])}" if info else "Bloque de código"
            parts.append(
                f'<details class="md-code-block"{open_attr}><summary>{label}</summary>'
                f'<pre class="md-code"><code>{esc(block["text"])}</code></pre></details>'
            )
        elif kind == "list":
            tag = "ol" if block["ordered"] else "ul"
            items = "".join(f"<li>{_inline(item)}</li>" for item in block["items"])
            parts.append(f"<{tag}>" + items + f"</{tag}>")
        elif kind == "quote":
            parts.append(f'<blockquote><p>{_inline(block["text"]).replace(chr(10), "<br>")}</p></blockquote>')
        elif kind == "table":
            headers = block["header"]
            head_cells = "".join(
                f'<th scope="col">{_inline(cell)}</th>' for cell in headers
            )
            body_rows = []
            for row in block["rows"]:
                cells = []
                for column, cell in enumerate(row):
                    label = headers[column] if column < len(headers) else ""
                    label_text = _plain_text(label)[:MAX_TABLE_LABEL_CHARS]
                    cells.append(
                        f'<td data-label="{esc(label_text)}"><span>{_inline(cell)}</span></td>'
                    )
                body_rows.append(f'<tr>{"".join(cells)}</tr>')
            table_html = (
                '<div class="md-table-wrap"><table>'
                f"<thead><tr>{head_cells}</tr></thead>"
                f"<tbody>{''.join(body_rows)}</tbody></table></div>"
            )
            if block.get("truncated"):
                table_html += (
                    '<p class="hint">Tabla recortada en la vista legible; '
                    'el original completo está en Fuentes.</p>'
                )
            parts.append(table_html)
        elif kind == "hr":
            parts.append("<hr>")
    return "\n".join(parts)


def _fallback_reading() -> dict:
    message = (
        "Documento extenso o demasiado complejo para la vista legible; "
        "el Markdown original exacto está en Fuentes."
    )
    return {
        "outline": f'<p class="hint">{esc(message)}</p>',
        "body": f'<div class="md-fallback"><p class="hint">{esc(message)}</p></div>',
    }


def render_markdown_reading(text: str) -> dict:
    """Return `outline` and `body` HTML for a readable, escaped Markdown view."""
    normalized = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if len(normalized) > MAX_READING_CHARS or normalized.count("\n") > MAX_READING_LINES:
        return _fallback_reading()
    blocks = _parse_blocks(normalized.split("\n"))
    if len(blocks) > MAX_PREVIEW_BLOCKS:
        return _fallback_reading()
    if blocks and blocks[0]["type"] == "heading" and blocks[0]["level"] == 1:
        blocks = blocks[1:]

    intro: list[dict] = []
    sections: list[dict] = []
    for block in blocks:
        if block["type"] == "heading":
            sections.append({"heading": block, "blocks": []})
        elif sections:
            sections[-1]["blocks"].append(block)
        else:
            intro.append(block)

    for number, section in enumerate(sections, 1):
        section["id"] = f"lectura-{number}"
        section["plain"] = _plain_text(section["heading"]["text"])
        section["excerpt"] = _excerpt(section["blocks"])

    outline_items: list[str] = []
    outline_total = 0
    skip_level: int | None = None
    for section in sections:
        heading = section["heading"]
        level = heading["level"]
        if skip_level is not None:
            if level <= skip_level:
                skip_level = None
            else:
                continue
        if NAV_SKIP_RE.search(section["plain"]):
            skip_level = level
            continue
        outline_total += 1
        if len(outline_items) >= MAX_OUTLINE:
            continue
        excerpt = section["excerpt"]
        excerpt_html = (
            f' <span class="outline-excerpt">“{esc(excerpt)}”</span>' if excerpt else ""
        )
        outline_items.append(
            f'<li class="outline-item outline-l{min(level, 6)}">'
            f'<a href="#{section["id"]}">{_inline(heading["text"])}</a>{excerpt_html}</li>'
        )
    if outline_total > MAX_OUTLINE:
        outline_items.append(
            f'<li class="outline-more">… y {outline_total - MAX_OUTLINE} secciones más en el texto completo.</li>'
        )
    if not outline_items:
        outline_html = (
            '<p class="hint">El documento no declara otros títulos; el texto completo aparece abajo.</p>'
        )
    else:
        outline_html = f'<ol class="md-outline-list">{"".join(outline_items)}</ol>'

    body_parts: list[str] = []
    if intro:
        body_parts.append(f'<div class="md-intro">{_render_blocks(intro)}</div>')
    for index, section in enumerate(sections):
        heading = section["heading"]
        tag_level = max(2, min(heading["level"], 6))
        heading_html = (
            f'<h{tag_level} id="{section["id"]}" class="md-heading">'
            f'{_inline(heading["text"])}</h{tag_level}>'
        )
        backlink = (
            '<p class="md-back"><a href="#lectura-indice">Volver al índice de lectura</a></p>'
        )
        if section["blocks"]:
            open_attr = " open" if index == 0 else ""
            body_parts.append(
                f'<section class="md-section" aria-labelledby="{section["id"]}">'
                f"{heading_html}{backlink}"
                f'<details class="md-content"{open_attr}>'
                '<summary>Mostrar u ocultar el contenido de esta sección</summary>'
                f'<div class="md-prose">{_render_blocks(section["blocks"])}</div>'
                "</details></section>"
            )
        else:
            body_parts.append(
                f'<section class="md-section" aria-labelledby="{section["id"]}">'
                f"{heading_html}{backlink}</section>"
            )
    return {"outline": outline_html, "body": "\n".join(body_parts)}


def _bound_lead(text: str) -> str:
    if len(text) > MAX_LEAD:
        snippet = text[: MAX_LEAD - 1]
        return (snippet.rpartition(" ")[0] or snippet).rstrip() + "…"
    return text


def extract_lead(text: str) -> str | None:
    """Bounded authored excerpt from a preferred section or the first meaningful prose."""
    normalized = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if len(normalized) > MAX_LEAD_SCAN_CHARS:
        normalized = normalized[:MAX_LEAD_SCAN_CHARS]
    blocks = _parse_blocks(normalized.split("\n"))
    if blocks and blocks[0]["type"] == "heading" and blocks[0]["level"] == 1:
        blocks = blocks[1:]

    for index, block in enumerate(blocks):
        if block["type"] != "heading":
            continue
        heading_plain = _plain_text(block["text"])
        if not PREFERRED_LEAD_RE.match(heading_plain) or NAV_SKIP_RE.search(heading_plain):
            continue
        collected: list[dict] = []
        level = block["level"]
        following = index + 1
        while following < len(blocks):
            candidate = blocks[following]
            if candidate["type"] == "heading" and candidate["level"] <= level:
                break
            collected.append(candidate)
            following += 1
        for candidate in collected:
            plain = _block_plain_text(candidate)
            if plain:
                return _bound_lead(plain)

    skip_level: int | None = None
    for block in blocks:
        if block["type"] == "heading":
            if skip_level is not None:
                if block["level"] <= skip_level:
                    skip_level = None
                else:
                    continue
            if skip_level is None and NAV_SKIP_RE.search(_plain_text(block["text"])):
                skip_level = block["level"]
            continue
        if skip_level is not None:
            continue
        plain = _block_plain_text(block)
        if plain:
            return _bound_lead(plain)
    return None
