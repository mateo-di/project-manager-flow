"""Render Markdown plan files as self-contained Spanish HTML (`pm html`)."""

from __future__ import annotations

import html
import json
import os
import re
import shlex
import stat
import sys
import tempfile
from pathlib import Path

GENERATOR_MARKER = '<meta name="generator" content="pm-flow html">'
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_SOURCE_BYTES = 4 * 1024 * 1024
MAX_OUTPUT_BYTES = 6 * 1024 * 1024
MAX_STEPS = 200
MAX_EDGES = 400
MAX_TRACE_ITEMS = 400
MAX_TRACE_REFS = 1000
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
OUTPUT_NAMES = {
    "prd": "prd.html",
    "proposal": "prd.html",
    "design": "spec.html",
    "spec": "spec.html",
    "spec-dev": "spec.html",
    "tasks": "workplan.html",
    "workplan": "workplan.html",
}
EDGE_ORDER = ("normal", "exception", "block", "wait", "parallel", "recovery")
EDGE_LABELS = {
    "normal": "normal",
    "exception": "excepción",
    "block": "bloqueo",
    "wait": "espera",
    "parallel": "paralelo",
    "recovery": "recuperación",
}
EDGE_ALIASES = {
    **{kind: kind for kind in EDGE_ORDER},
    "excepción": "exception", "excepcion": "exception",
    "bloqueo": "block", "espera": "wait", "paralelo": "parallel",
    "recuperación": "recovery", "recuperacion": "recovery",
}
STATUS_LABELS = {"propuesto": "Propuesto", "verificado": "Verificado", "pendiente": "Pendiente"}
APPROVAL_LABELS = {
    "aprobado": ("verificado", "Aprobado"),
    "pendiente": ("pendiente", "Pendiente"),
    "rechazado": ("rechazado", "Rechazado"),
}
TRACE_FIELDS = {
    "requisitos": ("escenarios", "tareas", "pruebas"),
    "escenarios": ("requisitos", "tareas", "pruebas"),
    "tareas": ("requisitos", "pruebas"),
    "pruebas": ("escenarios",),
}
TRACE_TITLES = {"requisitos": "Requisitos", "escenarios": "Escenarios", "tareas": "Tareas", "pruebas": "Pruebas"}
TRACE_SLUGS = {"requisitos": "requisito", "escenarios": "escenario", "tareas": "tarea", "pruebas": "prueba"}
ARROW_SVG = (
    '<svg class="edge-arrow" viewBox="0 0 24 12" aria-hidden="true" focusable="false">'
    '<path d="M1 6 H21 M16 2 L21 6 L16 10"/></svg>'
)
SOURCE_MARKER_RE = re.compile(rb'<meta name="pm-flow-source" content="([^"]*)">')
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
PRE_TAG_RE = re.compile(
    r"^ {0,3}(?:<div(?:\s[^>]*)?>\s*)?<pre(?=[\s>]|$)|</pre\s*>", re.IGNORECASE
)

CSS = """
*, *::before, *::after { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color: #172033; background: #f4f6fb; line-height: 1.55; overflow-wrap: anywhere; }
a { color: #0b4fbe; text-underline-offset: 3px; }
a:focus-visible, summary:focus-visible { outline: 3px solid #1d4ed8; outline-offset: 2px; border-radius: 3px; }
.skip { position: absolute; left: -9999px; top: 0; background: #fff; padding: .5rem .75rem; } .skip:focus { left: 1rem; top: 1rem; z-index: 10; }
.wrap { width: 100%; max-width: 1040px; margin: 0 auto; padding: 1rem; }
header.page-header, nav#mapa, section, footer { background: #fff; border: 1px solid #cbd5e1; border-radius: .9rem; padding: 1rem; margin: 1rem 0; } header.page-header { padding: 1.15rem 1rem; }
.eyebrow { margin: 0 0 .25rem; font-size: .8rem; letter-spacing: .06em; text-transform: uppercase; color: #0b4fbe; font-weight: 700; }
h1 { margin: .1rem 0 .5rem; font-size: clamp(1.45rem, 4vw, 2.2rem); line-height: 1.2; } h2 { font-size: clamp(1.15rem, 3vw, 1.45rem); margin: 1.35rem 0 .5rem; } h2:first-child, h3:first-child { margin-top: .2rem; } h3 { font-size: 1.05rem; margin: 1rem 0 .35rem; } h4 { font-size: .95rem; margin: .75rem 0 .3rem; }
.meta, .doc-map, .legend, .diagram-edges, .diagram-edge, .trace-head { display: flex; flex-wrap: wrap; }
.meta { margin: .25rem 0 0; gap: .4rem .6rem; font-size: .9rem; color: #4b5563; } .meta-item { background: #f1f5ff; border: 1px solid #dbe6ff; border-radius: 999px; padding: .15rem .55rem; }
.doc-map { gap: .3rem .9rem; list-style: none; padding-left: 0; } .flow-map { columns: 2 220px; padding-left: 1.25rem; } .flow-map li { break-inside: avoid; }
.legend { list-style: none; padding: 0; gap: .35rem .8rem; font-size: .82rem; } .legend li { display: flex; align-items: center; gap: .3rem; }
.swatch { display: inline-block; width: 1.6rem; height: 0; border-top: 3px solid #1d4ed8; } .swatch.edge-exception { border-top-style: dashed; border-color: #b91c1c; } .swatch.edge-block { border-top-style: dotted; border-color: #7c2d12; } .swatch.edge-wait { border-top-style: dashed; border-color: #6d28d9; } .swatch.edge-parallel { border-top-style: double; border-color: #0f766e; } .swatch.edge-recovery { border-top-style: dashed; border-color: #4d7c0f; }
.flow-diagram { display: grid; gap: .65rem; }
.diagram-source, .trace-item { border: 1px solid #cbd5e1; border-radius: .65rem; padding: .55rem .7rem; background: #fbfdff; min-width: 0; } .diagram-node { font-weight: 700; display: inline-block; }
.diagram-edges { list-style: none; margin: .35rem 0 0; padding: 0; gap: .35rem .5rem; }
.diagram-edge { align-items: center; gap: .25rem; border: 1px solid currentColor; border-radius: .45rem; padding: .15rem .45rem; font-size: .82rem; max-width: 100%; text-decoration: underline; }
.edge-arrow { width: 1.5rem; height: .75rem; flex: none; } .edge-arrow path { fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.edge-normal { color: #1d4ed8; } .edge-exception { color: #b91c1c; } .edge-exception .edge-arrow path { stroke-dasharray: 4 2; } .edge-block { color: #7c2d12; } .edge-block .edge-arrow path { stroke-dasharray: 1 3; } .edge-wait { color: #6d28d9; } .edge-wait .edge-arrow path { stroke-dasharray: 6 2; } .edge-parallel { color: #0f766e; } .edge-parallel .edge-arrow path { stroke-dasharray: 7 2 1 2; } .edge-recovery { color: #4d7c0f; } .edge-recovery .edge-arrow path { stroke-dasharray: 3 2; }
.diagram-target { font-weight: 700; }
.step { border: 1px solid #cbd5e1; border-left: 5px solid #0b4fbe; border-radius: .75rem; padding: .75rem 1rem; margin: .75rem 0; background: #fcfdff; } .backlink { margin: .25rem 0 .5rem; font-size: .85rem; }
.badge { display: inline-block; border: 1px solid transparent; border-radius: 999px; padding: .05rem .5rem; font-size: .78rem; font-weight: 700; white-space: normal; } .badge.propuesto { background: #e0ecff; color: #0b3a82; border-color: #7aa7e8; } .badge.verificado { background: #e3f6ea; color: #0b5a2b; border-color: #6cc28c; } .badge.pendiente { background: #fff4d6; color: #6b4a00; border-color: #d6a900; } .badge.declarado { background: #eef2f7; color: #334155; border-color: #94a3b8; } .badge.rechazado { background: #fde8e8; color: #7f1d1d; border-color: #e58a8a; }
.pending { color: #6b4a00; background: #fffaf0; border-left: 4px solid #d6a900; padding: .4rem .65rem; border-radius: .4rem; } .hint, .detail, .muted { color: #4b5563; font-size: .9rem; } .approval { margin: .55rem 0 0; }
dl.step-facts { display: grid; grid-template-columns: minmax(5.5rem, 8rem) minmax(0, 1fr); gap: .25rem .75rem; margin: .5rem 0; } dl.step-facts dt { font-weight: 700; } dl.step-facts dd { margin: 0; min-width: 0; } dl.step-facts ul { margin: 0; padding-left: 1.1rem; }
details { border: 1px solid #cbd5e1; border-radius: .6rem; padding: .45rem .7rem; margin: .55rem 0; background: #fff; } summary { cursor: pointer; font-weight: 600; }
pre { margin: .5rem 0 0; padding: .6rem; background: #f6f8fc; border: 1px solid #dbe3f0; border-radius: .5rem; max-width: 100%; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .82rem; line-height: 1.45; } code { font-family: inherit; }
.trace-list { display: grid; gap: .45rem; } .trace-item { border-radius: .55rem; padding: .5rem .7rem; background: #fff; } .trace-head { align-items: center; gap: .35rem; } .trace-links { margin: .35rem 0 0; } .missing-ref { color: #7f1d1d; }
.edge-chip { font-size: .78rem; font-weight: 700; padding: .03rem .4rem; border-radius: .35rem; border: 1px solid currentColor; } .edge-chip.edge-normal { color: #1d4ed8; } .edge-chip.edge-exception { color: #b91c1c; } .edge-chip.edge-block { color: #7c2d12; } .edge-chip.edge-wait { color: #6d28d9; } .edge-chip.edge-parallel { color: #0f766e; } .edge-chip.edge-recovery { color: #4d7c0f; }
footer { font-size: .85rem; color: #4b5563; }
@media (max-width: 640px) { .wrap { padding: .65rem; } header.page-header, nav#mapa, section, footer { padding: .8rem; } dl.step-facts { grid-template-columns: 1fr; } dl.step-facts dt { margin-top: .25rem; } .flow-map { columns: 1; } }
@media print { body { background: #fff; } details { break-inside: avoid; } }
""".strip()


class PlanHtmlError(Exception):
    """A user-facing error for `pm html`."""


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def _read_regular(path: Path, label: str, max_bytes: int) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise PlanHtmlError(f"{label} not found: {path}") from None
    except OSError as exc:
        raise PlanHtmlError(f"cannot read {label} {path}: {exc}") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise PlanHtmlError(f"{label} is not a regular file: {path}")
        if info.st_size > max_bytes:
            raise PlanHtmlError(f"{label} is too large (limit {max_bytes} bytes): {path}")
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise PlanHtmlError(f"{label} is too large (limit {max_bytes} bytes): {path}")
            chunks.append(chunk)
        data = b"".join(chunks)
    except OSError as exc:
        raise PlanHtmlError(f"cannot read {label} {path}: {exc}") from None
    finally:
        os.close(fd)
    if b"\x00" in data:
        raise PlanHtmlError(f"{label} contains a NUL byte: {path}")
    return data


def _decode(data: bytes, label: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise PlanHtmlError(f"{label} is not valid UTF-8") from None


def _reject_path_symlinks(path: Path, label: str, shown: str) -> None:
    raw = path if path.is_absolute() else Path.cwd() / path
    current = Path(raw.anchor)
    for part in raw.parts[1:]:
        if part == ".":
            continue
        if part == "..":
            current = current.parent
            continue
        current = current / part
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise PlanHtmlError(f"cannot inspect {label} {shown}: {exc}") from None
        if stat.S_ISLNK(info.st_mode):
            raise PlanHtmlError(f"{label} path contains a symlink: {shown}")


def _read_source(source_arg: str) -> tuple[Path, str, int]:
    if not source_arg:
        raise PlanHtmlError("SOURCE.md is required")
    if "\x00" in source_arg:
        raise PlanHtmlError("SOURCE path contains a NUL byte")
    source_path = Path(os.path.expanduser(source_arg))
    _reject_path_symlinks(source_path, "SOURCE", source_arg)
    try:
        info = os.lstat(source_path)
    except FileNotFoundError:
        raise PlanHtmlError(f"SOURCE not found: {source_arg}") from None
    except OSError as exc:
        raise PlanHtmlError(f"cannot inspect SOURCE {source_arg}: {exc}") from None
    if stat.S_ISLNK(info.st_mode):
        raise PlanHtmlError(f"SOURCE path contains a symlink: {source_arg}")
    if not stat.S_ISREG(info.st_mode):
        raise PlanHtmlError(f"SOURCE is not a regular file: {source_arg}")
    if source_path.suffix.lower() != ".md":
        raise PlanHtmlError(f"SOURCE must be a .md file: {source_arg}")
    raw = _read_regular(source_path, "SOURCE", MAX_SOURCE_BYTES)
    return source_path, _decode(raw, "SOURCE"), len(raw)


def _resolve_include(rel: str, base_dir: Path) -> tuple[Path, str]:
    if not isinstance(rel, str) or not rel.strip():
        raise PlanHtmlError("--include must be a relative .md path")
    if "\x00" in rel:
        raise PlanHtmlError("--include path contains a NUL byte")
    if rel.startswith("~"):
        raise PlanHtmlError(f"--include must be a relative path inside the source directory: {rel}")
    candidate = Path(rel)
    if candidate.is_absolute():
        raise PlanHtmlError(f"--include must be a relative path inside the source directory: {rel}")
    if ".." in candidate.parts:
        raise PlanHtmlError(f"--include must not use '..' traversal: {rel}")
    parts = candidate.parts
    if not parts:
        raise PlanHtmlError("--include must be a relative .md path")
    if candidate.suffix.lower() != ".md":
        raise PlanHtmlError(f"--include must be a .md file: {rel}")
    current = base_dir
    for part in parts:
        current = current / part
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            raise PlanHtmlError(f"--include not found: {rel}") from None
        except OSError as exc:
            raise PlanHtmlError(f"cannot inspect --include {rel}: {exc}") from None
        if stat.S_ISLNK(info.st_mode):
            raise PlanHtmlError(f"--include path contains a symlink: {rel}")
    if not stat.S_ISREG(info.st_mode):
        raise PlanHtmlError(f"--include is not a regular file: {rel}")
    base_real = os.path.realpath(base_dir)
    target_real = os.path.realpath(base_dir / rel)
    if target_real != base_real and not target_real.startswith(base_real + os.sep):
        raise PlanHtmlError(f"--include escapes the source directory: {rel}")
    return current, Path(*parts).as_posix()


def _output_name(source_path: Path) -> str:
    return OUTPUT_NAMES.get(source_path.stem.lower(), f"{source_path.stem}.html")


def _source_marker(source_name: str) -> bytes:
    return f'<meta name="pm-flow-source" content="{esc(source_name)}">'.encode()


def _existing_output(out_path: Path, source_name: str) -> bytes | None:
    try:
        info = os.lstat(out_path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PlanHtmlError(f"cannot inspect output {out_path}: {exc}") from None
    if stat.S_ISLNK(info.st_mode):
        raise PlanHtmlError(f"refusing to write output through a symlink: {out_path}")
    if not stat.S_ISREG(info.st_mode):
        raise PlanHtmlError(f"output is not a regular file: {out_path}")
    data = _read_regular(out_path, "output", MAX_OUTPUT_BYTES)
    head = data[:4096]
    if GENERATOR_MARKER.encode("utf-8") not in head:
        raise PlanHtmlError(f"Refusing to overwrite unrelated HTML file: {out_path}")
    if _source_marker(source_name) not in head:
        match = SOURCE_MARKER_RE.search(head)
        owner = html.unescape(match.group(1).decode("utf-8", "replace")) if match else "an unknown primary"
        raise PlanHtmlError(
            f"Refusing to overwrite {out_path}: generated from another primary ({owner}), not {source_name}"
        )
    return data


def _atomic_write(out_path: Path, data: bytes, *, replace: bool) -> None:
    fd = tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".pm-html-", suffix=".tmp", dir=str(out_path.parent))
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if replace:
            os.replace(tmp, out_path)
            tmp = None
        else:
            try:
                os.link(tmp, out_path)
            except FileExistsError:
                raise PlanHtmlError(
                    f"Refusing to overwrite {out_path}: destination appeared before initial publish"
                ) from None
    except OSError as exc:
        raise PlanHtmlError(f"cannot write output {out_path}: {exc}") from None
    finally:
        if fd is not None:
            os.close(fd)
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _strip_html_comments(line: str, in_comment: bool) -> tuple[str, bool]:
    kept, i = [], 0
    while i < len(line):
        if in_comment:
            end = line.find("-->", i)
            if end < 0:
                return "".join(kept), True
            in_comment = False
            i = end + 3
        else:
            start = line.find("<!--", i)
            if start < 0:
                kept.append(line[i:])
                break
            kept.append(line[i:start])
            in_comment = True
            i = start + 4
    return "".join(kept), in_comment


def _update_pre_state(visible: str, in_pre: bool) -> bool:
    for tag in PRE_TAG_RE.findall(visible):
        in_pre = "<pre" in tag.lower()
    return in_pre


def _extract_pm_flow(text: str) -> str | None:
    lines = text.removeprefix("\ufeff").split("\n")
    blocks, i, in_comment, in_pre = [], 0, False, False
    while i < len(lines):
        line = lines[i].rstrip("\r")
        visible, next_comment = _strip_html_comments(line, in_comment)
        match = FENCE_RE.match(line) if not in_comment and not in_pre else None
        if match:
            fence, info = match.group(1), match.group(2).strip()
            char, length = fence[0], len(fence)
            is_pm_flow = match.start(1) == 0 and info.lower() == "pm-flow"
            indent = "" if is_pm_flow else r" {0,3}"
            closing = re.compile(rf"^{indent}{re.escape(char)}{{{length},}}[ \t]*$")
            body, closed = [], False
            i += 1
            while i < len(lines):
                candidate = lines[i].rstrip("\r")
                if closing.match(candidate):
                    closed = True
                    i += 1
                    break
                if is_pm_flow:
                    body.append(candidate)
                i += 1
            if is_pm_flow:
                if not closed:
                    raise PlanHtmlError("unterminated pm-flow fenced block in primary Markdown")
                blocks.append("\n".join(body))
            continue
        in_comment = next_comment
        in_pre = _update_pre_state(visible, in_pre)
        i += 1
    if len(blocks) > 1:
        raise PlanHtmlError("multiple pm-flow blocks are not supported; keep one in the primary Markdown")
    return blocks[0] if blocks else None


def _text_value(value, name: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    raise PlanHtmlError(f"{name} must be a string")


def _text_list(value, name: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    raise PlanHtmlError(f"{name} must be a string or a list of strings")


def _parse_approval(raw: dict) -> tuple[str, str, str | None]:
    value = raw.get("aprobacion")
    if value is None:
        return "pendiente", "Pendiente", "No declarada por el autor."
    detalle = None
    if isinstance(value, dict):
        estado = _text_value(value.get("estado"), "aprobacion.estado")
        detalle = _text_value(value.get("detalle"), "aprobacion.detalle")
    elif isinstance(value, str):
        estado = value
    else:
        raise PlanHtmlError("aprobacion must be a string or an object with estado and detalle")
    norm = (estado or "").strip().lower()
    if not norm:
        return "pendiente", "Pendiente", detalle or "No declarada por el autor."
    cls, label = APPROVAL_LABELS.get(norm, ("declarado", estado.strip()))
    return cls, label, detalle


def _parse_steps(raw_steps) -> list[dict]:
    if raw_steps is None:
        return []
    if not isinstance(raw_steps, list):
        raise PlanHtmlError("pasos must be a list")
    if len(raw_steps) > MAX_STEPS:
        raise PlanHtmlError(f"too many steps (pasos): limit {MAX_STEPS}")
    steps, seen, edge_total = [], set(), 0
    for index, raw in enumerate(raw_steps, 1):
        if not isinstance(raw, dict):
            raise PlanHtmlError(f"pasos[{index}] must be an object")
        sid = raw.get("id")
        if not isinstance(sid, str) or not SAFE_ID.fullmatch(sid):
            raise PlanHtmlError(f"pasos[{index}].id must be a valid ID (letters, digits, _ . -)")
        if sid in seen:
            raise PlanHtmlError(f"duplicate step ID: {sid}")
        seen.add(sid)
        raw_edges = raw.get("aristas", [])
        if raw_edges is None:
            raw_edges = []
        if not isinstance(raw_edges, list):
            raise PlanHtmlError(f"pasos[{sid}].aristas must be a list")
        if edge_total + len(raw_edges) > MAX_EDGES:
            raise PlanHtmlError(f"too many edges (aristas): limit {MAX_EDGES}")
        edge_total += len(raw_edges)
        edges = []
        for edge_index, raw_edge in enumerate(raw_edges, 1):
            if not isinstance(raw_edge, dict):
                raise PlanHtmlError(f"pasos[{sid}].aristas[{edge_index}] must be an object with destino and tipo")
            destino = raw_edge.get("destino")
            if not isinstance(destino, str) or not destino:
                raise PlanHtmlError(f"pasos[{sid}].aristas[{edge_index}].destino must be a step ID")
            tipo_raw = raw_edge.get("tipo")
            if not isinstance(tipo_raw, str):
                raise PlanHtmlError(f"pasos[{sid}].aristas[{edge_index}].tipo must be a string")
            tipo = EDGE_ALIASES.get(tipo_raw.strip().lower())
            if tipo is None:
                raise PlanHtmlError(
                    f"unknown edge tipo {tipo_raw!r} in paso {sid}; use one of: {', '.join(EDGE_ORDER)}"
                )
            etiqueta = _text_value(raw_edge.get("etiqueta"), f"pasos[{sid}].aristas[{edge_index}].etiqueta")
            edges.append({"to": destino, "tipo": tipo, "etiqueta": etiqueta})
        steps.append({
            "id": sid,
            "titulo": _text_value(raw.get("titulo"), f"pasos[{sid}].titulo"),
            "actor": _text_list(raw.get("actor"), f"pasos[{sid}].actor"),
            "datos": _text_list(raw.get("datos"), f"pasos[{sid}].datos"),
            "conclusion": _text_value(raw.get("conclusion"), f"pasos[{sid}].conclusion"),
            "ejemplo": _text_value(raw.get("ejemplo"), f"pasos[{sid}].ejemplo"),
            "estado": _text_value(raw.get("estado"), f"pasos[{sid}].estado"),
            "edges": edges,
        })
    for step in steps:
        for edge in step["edges"]:
            if edge["to"] not in seen:
                raise PlanHtmlError(f"edge from {step['id']} targets unknown step ID {edge['to']!r}")
    return steps


def _parse_trace(raw) -> dict | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise PlanHtmlError("trazabilidad must be an object")
    trace, item_total, ref_total = {}, 0, 0
    for category, fields in TRACE_FIELDS.items():
        raw_items = raw.get(category, [])
        if raw_items is None:
            raw_items = []
        if not isinstance(raw_items, list):
            raise PlanHtmlError(f"trazabilidad.{category} must be a list")
        if item_total + len(raw_items) > MAX_TRACE_ITEMS:
            raise PlanHtmlError(f"too many trace items: limit {MAX_TRACE_ITEMS}")
        item_total += len(raw_items)
        items, seen = [], set()
        for index, raw_item in enumerate(raw_items, 1):
            if not isinstance(raw_item, dict):
                raise PlanHtmlError(f"trazabilidad.{category}[{index}] must be an object")
            tid = raw_item.get("id")
            if not isinstance(tid, str) or not SAFE_ID.fullmatch(tid):
                raise PlanHtmlError(f"trazabilidad.{category}[{index}].id must be a valid ID")
            if tid in seen:
                raise PlanHtmlError(f"duplicate trace ID {tid!r} in {category}")
            seen.add(tid)
            item = {
                "id": tid,
                "texto": _text_value(raw_item.get("texto"), f"trazabilidad.{category}[{tid}].texto"),
                "estado": _text_value(raw_item.get("estado"), f"trazabilidad.{category}[{tid}].estado"),
            }
            for field in fields:
                refs = _text_list(raw_item.get(field), f"trazabilidad.{category}[{tid}].{field}")
                ref_total += len(refs)
                if ref_total > MAX_TRACE_REFS:
                    raise PlanHtmlError(f"too many trace references: limit {MAX_TRACE_REFS}")
                item[field] = refs
            items.append(item)
        trace[category] = items
    return trace


def _validate_contract(raw: dict) -> dict:
    return {
        "version": _text_value(raw.get("version"), "version"),
        "titulo": _text_value(raw.get("titulo"), "titulo"),
        "resumen": _text_value(raw.get("resumen"), "resumen"),
        "decisiones_pendientes": _text_list(raw.get("decisiones_pendientes"), "decisiones_pendientes"),
        "alcance": _text_value(raw.get("alcance"), "alcance"),
        "limites": _text_list(raw.get("limites"), "limites"),
        "aprobacion": _parse_approval(raw),
        "pasos": _parse_steps(raw.get("pasos")),
        "trazabilidad": _parse_trace(raw.get("trazabilidad")),
    }


def _reject_json_constant(value: str):
    raise ValueError(f"invalid JSON constant: {value}")


def _reject_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def _parse_contract(text: str) -> dict | None:
    block = _extract_pm_flow(text)
    if block is None:
        return None
    try:
        raw = json.loads(block, parse_constant=_reject_json_constant, object_pairs_hook=_reject_duplicate_keys)
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise PlanHtmlError(f"invalid JSON in pm-flow block: {exc}") from None
    if not isinstance(raw, dict):
        raise PlanHtmlError("pm-flow block must contain a JSON object")
    return _validate_contract(raw)


def _badge(value) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        cls, label = "pendiente", "Pendiente"
    elif text.lower() in STATUS_LABELS:
        cls = text.lower()
        label = STATUS_LABELS[cls]
    else:
        cls, label = "declarado", text
    return f'<span class="badge {cls}">{esc(label)}</span>'


def _heading_title(line: str) -> str | None:
    i = 0
    while i < len(line) and i < 3 and line[i] == " ":
        i += 1
    if i >= len(line) or line[i] != "#":
        return None
    j = i + 1
    if j < len(line) and line[j] not in " \t":
        return None
    content = line[j:].strip()
    if not content:
        return None
    end = len(content)
    k = end
    while k > 0 and content[k - 1] == "#":
        k -= 1
    if k < end and (k == 0 or content[k - 1] in " \t"):
        content = content[:k].rstrip()
    return content or None


def _page_title(source_text: str, contract: dict | None, source_path: Path) -> str:
    if contract and contract["titulo"] and contract["titulo"].strip():
        return contract["titulo"].strip()
    for index, line in enumerate(source_text.splitlines()):
        if index == 0 and line.startswith("\ufeff"):
            line = line[1:]
        title = _heading_title(line)
        if title:
            return title
    return source_path.stem


def _edge_label(edge: dict) -> str:
    label = EDGE_LABELS[edge["tipo"]]
    return f'{edge["etiqueta"]} · {label}' if edge.get("etiqueta") else label


def _approval_html(contract: dict | None) -> str:
    cls, label, detail = contract["aprobacion"] if contract else ("pendiente", "Pendiente", "No declarada por el autor.")
    detail_html = f' <span class="detail">{esc(detail)}</span>' if detail else ""
    return (
        f'<p class="approval"><strong>Aprobación:</strong> '
        f'<span class="badge {cls}">{esc(label)}</span>{detail_html}</p>'
    )


def _render_legend() -> str:
    items = "".join(
        f'<li><span class="swatch edge-{kind}" aria-hidden="true"></span> {esc(EDGE_LABELS[kind])}</li>'
        for kind in EDGE_ORDER
    )
    return f'<ul class="legend" aria-label="Tipos de conexión">{items}</ul>'


def _render_diagram(steps: list[dict]) -> str:
    groups = []
    for step in steps:
        sid = step["id"]
        title = step["titulo"] or "(sin título declarado)"
        edges = []
        for edge in step["edges"]:
            label = _edge_label(edge)
            edges.append(
                f'<li><a class="diagram-edge edge-{edge["tipo"]}" href="#paso-{esc(edge["to"])}" '
                f'data-tipo="{edge["tipo"]}">{ARROW_SVG}'
                f'<span class="edge-label">{esc(label)}</span> '
                f'<span class="diagram-target">{esc(edge["to"])}</span></a></li>'
            )
        body = (
            f'<ul class="diagram-edges">{"".join(edges)}</ul>'
            if edges else '<p class="pending">Pendiente: sin conexiones declaradas.</p>'
        )
        groups.append(
            f'<article class="diagram-source" id="diagrama-paso-{esc(sid)}">'
            f'<a class="diagram-node" href="#paso-{esc(sid)}">{esc(sid)} — {esc(title)}</a>'
            f'{body}</article>'
        )
    hint = "Cada bloque parte de un paso y enlaza con sus destinos; las flechas se etiquetan por tipo."
    return (
        '<section id="diagrama" aria-labelledby="diagrama-titulo">'
        '<h3 id="diagrama-titulo">Diagrama del flujo</h3>'
        f'<p class="hint">{esc(hint)}</p>'
        f'<div class="flow-diagram">{"".join(groups)}</div>'
        '</section>'
    )


def _render_step(step: dict) -> str:
    sid = step["id"]
    title = step["titulo"] or "(sin título declarado)"
    actor = (
        f'<ul>{"".join(f"<li>{esc(item)}</li>" for item in step["actor"])}</ul>'
        if step["actor"] else '<span class="badge pendiente">Pendiente: sin actor declarado</span>'
    )
    datos = (
        f'<ul>{"".join(f"<li>{esc(item)}</li>" for item in step["datos"])}</ul>'
        if step["datos"] else '<span class="badge pendiente">Pendiente: sin datos declarados</span>'
    )
    conclusion = (
        esc(step["conclusion"]) if step["conclusion"]
        else '<span class="badge pendiente">Pendiente: sin conclusión declarada</span>'
    )
    example = (
        f'<details class="example"><summary>Ejemplo — {esc(sid)}</summary>'
        f'<pre>{esc(step["ejemplo"])}</pre></details>'
        if step["ejemplo"] else '<p class="pending">Pendiente: sin ejemplo declarado.</p>'
    )
    if step["edges"]:
        outs = []
        for edge in step["edges"]:
            note = f' <span class="edge-note">— {esc(edge["etiqueta"])}</span>' if edge.get("etiqueta") else ""
            outs.append(
                f'<li><span class="edge-chip edge-{edge["tipo"]}">{esc(EDGE_LABELS[edge["tipo"]])}</span> '
                f'<a href="#paso-{esc(edge["to"])}">{esc(edge["to"])}</a>{note}</li>'
            )
        outputs = f'<ul class="outs">{"".join(outs)}</ul>'
    else:
        outputs = '<p class="pending">Pendiente: sin conexiones declaradas.</p>'
    return (
        f'<article class="step" id="paso-{esc(sid)}">\n'
        f'<h3>{esc(sid)} — {esc(title)}</h3>\n'
        '<p class="backlink"><a href="#mapa">Volver al mapa</a></p>\n'
        f'<p class="status-line"><strong>Estado:</strong> {_badge(step["estado"])}</p>\n'
        '<dl class="step-facts">\n'
        f'<dt>Actor</dt><dd>{actor}</dd>\n'
        f'<dt>Datos</dt><dd>{datos}</dd>\n'
        f'<dt>Conclusión</dt><dd>{conclusion}</dd>\n'
        '</dl>\n'
        f'{example}\n'
        f'<h4>Salidas</h4>\n{outputs}\n</article>'
    )


def _render_flow(contract: dict | None) -> str:
    steps = contract["pasos"] if contract else []
    parts = ['<section id="flujo" aria-labelledby="flujo-titulo">', '<h2 id="flujo-titulo">Flujo</h2>']
    if not steps:
        parts.append(
            '<p class="pending">Sin flujo declarado. Pendiente: no hay pasos en un bloque pm-flow; '
            'no se infiere ningún flujo.</p>'
        )
        parts.append("</section>")
        return "\n".join(parts)
    parts.append(
        '<p class="hint">Estados declarados por el autor: <strong>Propuesto</strong> (aún no verificado), '
        '<strong>Verificado</strong> (declarado verificado) y <strong>Pendiente</strong> (falta información o '
        'estado). La página no aprueba ni verifica nada por sí misma.</p>'
    )
    parts.append(_render_legend())
    parts.append(_render_diagram(steps))
    parts.append('<div class="steps">')
    parts.extend(_render_step(step) for step in steps)
    parts.append("</div></section>")
    return "\n".join(parts)


def _trace_refs(ids: list[str], declared: dict, slug: str, pending: str) -> str:
    if not ids:
        return f'<span class="badge pendiente">{esc(pending)}</span>'
    parts = []
    for ref in ids:
        if ref in declared:
            parts.append(f'<a href="#traza-{slug}-{esc(ref)}">{esc(ref)}</a>')
        else:
            parts.append(
                f'<span class="missing-ref">{esc(ref)} '
                '<span class="badge pendiente">Pendiente: no declarado</span></span>'
            )
    return ", ".join(parts)


def _render_trace(trace: dict | None) -> str:
    parts = [
        '<section id="trazabilidad" aria-labelledby="trazabilidad-titulo">',
        '<h2 id="trazabilidad-titulo">Trazabilidad</h2>',
    ]
    if trace is None or not any(trace[category] for category in TRACE_FIELDS):
        parts.append(
            '<p class="pending">Pendiente: sin trazabilidad declarada. '
            'No hay requisitos, escenarios, tareas ni pruebas en un bloque pm-flow.</p>'
        )
        parts.append("</section>")
        return "\n".join(parts)
    maps = {cat: {item["id"]: item for item in trace[cat]} for cat in TRACE_FIELDS}
    for category, fields in TRACE_FIELDS.items():
        parts.append(f"<h3>{esc(TRACE_TITLES[category])}</h3>")
        items = trace[category]
        if not items:
            parts.append(
                f'<p class="pending">Pendiente: no se declararon {esc(TRACE_TITLES[category].lower())}.</p>'
            )
            continue
        rendered = []
        for item in items:
            links = []
            for field in fields:
                pending = f"Pendiente: sin {field}"
                refs = _trace_refs(item[field], maps[field], TRACE_SLUGS[field], pending)
                links.append(f'<li>{esc(field.capitalize())}: {refs}</li>')
            texto = (
                esc(item["texto"]) if item["texto"]
                else '<span class="badge pendiente">Pendiente: sin texto</span>'
            )
            rendered.append(
                f'<article class="trace-item" id="traza-{TRACE_SLUGS[category]}-{esc(item["id"])}">'
                f'<div class="trace-head"><strong>{esc(item["id"])}</strong> '
                f'<span class="trace-text">{texto}</span> {_badge(item["estado"])}</div>'
                f'<ul class="trace-links">{"".join(links)}</ul></article>'
            )
        parts.append(f'<div class="trace-list">{"".join(rendered)}</div>')
    parts.append("</section>")
    return "\n".join(parts)


def _render_sources(sources: list[tuple[str, str]]) -> str:
    listing = "".join(
        f'<li>{esc(label)} — {"principal" if index == 0 else "incluida"}</li>'
        for index, (label, _) in enumerate(sources)
    )
    blocks = []
    for index, (label, text) in enumerate(sources):
        open_attr = " open" if index == 0 else ""
        blocks.append(
            f'<details class="source"{open_attr} id="fuente-{index + 1}">'
            f'<summary>Markdown original — {esc(label)}</summary>'
            f'<pre><code>{esc(text)}</code></pre></details>'
        )
    return (
        '<section id="fuentes" aria-labelledby="fuentes-titulo">'
        '<h2 id="fuentes-titulo">Fuentes</h2>'
        '<p>Solo se incluyen las fuentes indicadas explícitamente en la línea de comandos.</p>'
        f'<ul class="source-list">{listing}</ul>{"".join(blocks)}</section>'
    )


def _render_map(contract: dict | None) -> str:
    doc_items = (
        ("#resumen", "Resumen"),
        ("#alcance", "Alcance y límites"),
        ("#flujo", "Flujo"),
        ("#trazabilidad", "Trazabilidad"),
        ("#fuentes", "Fuentes"),
    )
    doc_list = "".join(f'<li><a href="{href}">{esc(label)}</a></li>' for href, label in doc_items)
    parts = ['<nav id="mapa" aria-label="Mapa del documento">', '<h2>Mapa</h2>',
             f'<ul class="doc-map">{doc_list}</ul>']
    steps = contract["pasos"] if contract else []
    if steps:
        flow_items = "".join(
            f'<li><a href="#paso-{esc(step["id"])}">{esc(step["id"])} — '
            f'{esc(step["titulo"] or "(sin título declarado)")}</a></li>'
            for step in steps
        )
        parts.append(f'<h2 id="mapa-flujo">Mapa del flujo</h2><ol class="flow-map">{flow_items}</ol>')
    parts.append("</nav>")
    return "\n".join(parts)


def _render_summary(contract: dict | None) -> str:
    summary = (
        f'<p class="summary">{esc(contract["resumen"])}</p>'
        if contract and contract["resumen"] and contract["resumen"].strip()
        else '<p class="pending">Pendiente: sin resumen declarado por el autor.</p>'
    )
    decisions = contract["decisiones_pendientes"] if contract else []
    if decisions:
        decisions_html = '<ul class="decisions">' + "".join(
            f"<li>{esc(item)}</li>" for item in decisions
        ) + "</ul>"
    else:
        decisions_html = '<p class="pending">Pendiente: sin decisiones pendientes declaradas.</p>'
    return (
        '<section id="resumen" aria-labelledby="resumen-titulo">'
        '<h2 id="resumen-titulo">Resumen</h2>'
        f'{summary}<h3>Decisiones pendientes</h3>{decisions_html}{_approval_html(contract)}'
        '</section>'
    )


def _render_scope(contract: dict | None) -> str:
    alcance = (
        f'<p>{esc(contract["alcance"])}</p>'
        if contract and contract["alcance"] and contract["alcance"].strip()
        else '<p class="pending">Pendiente: sin alcance declarado.</p>'
    )
    limits = contract["limites"] if contract else []
    limits_html = (
        '<ul>' + "".join(f"<li>{esc(item)}</li>" for item in limits) + "</ul>"
        if limits else '<p class="pending">Pendiente: sin límites declarados.</p>'
    )
    return (
        '<section id="alcance" aria-labelledby="alcance-titulo">'
        '<h2 id="alcance-titulo">Alcance y límites</h2>'
        f'<h3>Alcance</h3>{alcance}<h3>Límites</h3>{limits_html}'
        '</section>'
    )


def _render_page(source_path: Path, sources: list[tuple[str, str]], contract: dict | None) -> str:
    primary_text = sources[0][1]
    title = _page_title(primary_text, contract, source_path)
    present = contract is not None
    version = contract["version"] if contract and contract["version"] else None
    version_html = esc(version) if version else '<span class="badge pendiente">No declarada</span>'
    header = (
        '<header class="page-header">'
        '<p class="eyebrow">Plan HTML · página estática</p>'
        f'<h1>{esc(title)}</h1>'
        '<p class="meta">'
        f'<span class="meta-item">Contrato pm-flow: {"presente" if present else "ausente"}</span>'
        f'<span class="meta-item">Versión: {version_html}</span>'
        '</p></header>'
    )
    footer = (
        '<footer><p>Página generada manualmente con <code>pm html</code>. Es estática: no incluye JavaScript ni '
        'recursos externos. No se carga automáticamente en sesiones nuevas; refleja solo lo declarado por el '
        'autor y no aprueba ni verifica el plan. La revisión y la aprobación quedan a cargo de la persona '
        'usuaria.</p></footer>'
    )
    main = "\n".join([
        '<main id="contenido">',
        _render_summary(contract),
        _render_map(contract),
        _render_scope(contract),
        _render_flow(contract),
        _render_trace(contract["trazabilidad"] if contract else None),
        _render_sources(sources),
        '</main>',
    ])
    body = f'<a class="skip" href="#contenido">Saltar al contenido</a>\n<div class="wrap">\n{header}\n{main}\n{footer}\n</div>'
    return "\n".join([
        '<!doctype html>',
        '<html lang="es">',
        '<head>',
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        GENERATOR_MARKER,
        _source_marker(source_path.name).decode("utf-8"),
        f'<title>{esc(title)}</title>',
        f'<style>\n{CSS}\n</style>',
        '</head>',
        '<body>',
        body,
        '</body>',
        '</html>',
        '',
    ])


def _command_hint(source_arg: str, includes: list[str]) -> str:
    args = ["pm", "html", source_arg]
    for rel in includes:
        args.extend(["--include", rel])
    return shlex.join(args)


def render_command(source_arg: str, includes: list[str], check: bool) -> int:
    source_path, source_text, total = _read_source(source_arg)
    if total > MAX_TOTAL_SOURCE_BYTES:
        raise PlanHtmlError(f"total input Markdown is too large (limit {MAX_TOTAL_SOURCE_BYTES} bytes)")
    contract = _parse_contract(source_text)
    sources = [(source_path.name, source_text)]
    for rel in includes:
        include_path, label = _resolve_include(rel, source_path.parent)
        raw = _read_regular(include_path, f"--include {label}", MAX_SOURCE_BYTES)
        total += len(raw)
        if total > MAX_TOTAL_SOURCE_BYTES:
            raise PlanHtmlError(f"total input Markdown is too large (limit {MAX_TOTAL_SOURCE_BYTES} bytes)")
        sources.append((label, _decode(raw, f"--include {label}")))
    out_path = source_path.parent / _output_name(source_path)
    rendered = _render_page(source_path, sources, contract).encode("utf-8")
    if len(rendered) > MAX_OUTPUT_BYTES:
        raise PlanHtmlError(f"rendered output HTML is too large (limit {MAX_OUTPUT_BYTES} bytes)")
    if b"\x00" in rendered:
        raise PlanHtmlError("rendered output contains a NUL byte")
    existing = _existing_output(out_path, source_path.name)
    hint = _command_hint(source_arg, includes)
    if check:
        if existing is None:
            print(f"Missing: {out_path} has not been generated from current Markdown {source_arg}; run {hint}")
            return 1
        if existing == rendered:
            print(f"Current: {out_path} matches current Markdown {source_arg}")
            return 0
        print(f"Stale: {out_path} does not match current Markdown {source_arg}; run {hint}")
        return 1
    _atomic_write(out_path, rendered, replace=existing is not None)
    print(f"Wrote {out_path} (0600, self-contained Spanish HTML)")
    return 0


def cmd_html(args) -> None:
    try:
        code = render_command(args.source, list(args.include or []), bool(args.check))
    except (PlanHtmlError, OSError, UnicodeError, RecursionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    raise SystemExit(code)
