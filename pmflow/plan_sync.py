"""Reconcile recognized plan Markdown files in one explicit directory (`pm html-sync`)."""

from __future__ import annotations

import os
import shlex
import stat
import sys
import time
from pathlib import Path

from . import plan_html as ph

STAGE_ROLES = ("prd", "spec", "workplan")
EXTRA_STEMS = ("architecture", "testing-plan")
MAX_RECOGNIZED_FILES = 64
MAX_INCLUDE_FILES = 64
MAX_RENDERED_BYTES = 16 * 1024 * 1024
DEFAULT_WATCH_INTERVAL = 0.5
_RETRY = object()


class _DriftError(ph.PlanHtmlError):
    pass


def _say(text: str, *, err: bool = False) -> None:
    print(text, file=sys.stderr if err else sys.stdout, flush=True)


def _classify_name(name: str) -> str | None:
    if not name.lower().endswith(".md"):
        return None
    stem = Path(name).stem.lower()
    if stem in EXTRA_STEMS:
        return stem
    return ph._role_key_from_name(name)


def _resolved_directory(directory_arg: str) -> Path:
    if not isinstance(directory_arg, str) or not directory_arg.strip():
        raise ph.PlanHtmlError("DIRECTORY is required")
    if "\x00" in directory_arg:
        raise ph.PlanHtmlError("DIRECTORY path contains a NUL byte")
    path = ph._normalize_path(directory_arg)
    ph._reject_path_symlinks(path, "DIRECTORY", directory_arg)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise ph.PlanHtmlError(f"DIRECTORY not found: {directory_arg}") from None
    except OSError as exc:
        raise ph.PlanHtmlError(f"cannot inspect DIRECTORY {directory_arg}: {exc}") from None
    if stat.S_ISLNK(info.st_mode):
        raise ph.PlanHtmlError(f"DIRECTORY path contains a symlink: {directory_arg}")
    if not stat.S_ISDIR(info.st_mode):
        raise ph.PlanHtmlError(f"DIRECTORY is not a directory: {directory_arg}")
    return path


def _validate_options(series, includes) -> list[str] | None:
    names = None
    if series is not None:
        if len(series) != 3:
            raise ph.PlanHtmlError("--series requires PRD.md SPEC.md WORKPLAN.md")
        names = list(series)
        for role, arg in zip(STAGE_ROLES, names):
            label = ph.ROLE_ERROR_LABELS[role]
            if not isinstance(arg, str) or not arg:
                raise ph.PlanHtmlError(f"{label}: a Markdown filename is required")
            if "\x00" in arg:
                raise ph.PlanHtmlError(f"{label} path contains a NUL byte")
            if (
                arg.startswith("~") or Path(arg).is_absolute() or Path(arg).name != arg
                or "/" in arg or "\\" in arg or arg in (".", "..")
            ):
                raise ph.PlanHtmlError(
                    f"--series {label} must be a bare filename in DIRECTORY: {arg}"
                )
            if ph._role_key_from_name(arg) != role:
                raise ph.PlanHtmlError(f"--series {label} must be {ph.ROLE_HINTS[role]}: {arg}")
        if len(set(names)) != 3:
            raise ph.PlanHtmlError("duplicate filename in --series")
    if len(includes) > MAX_INCLUDE_FILES:
        raise ph.PlanHtmlError(f"too many --include files (limit {MAX_INCLUDE_FILES})")
    for rel in includes:
        ph._validate_include_arg(rel)
    return names


def _scan_directory(dir_path: Path) -> list[dict]:
    dir_path = _resolved_directory(os.fspath(dir_path))
    found = []
    try:
        with os.scandir(dir_path) as entries:
            for entry in entries:
                role = _classify_name(entry.name)
                if role is None:
                    continue
                if len(found) >= MAX_RECOGNIZED_FILES:
                    raise ph.PlanHtmlError(
                        f"too many recognized plan files in DIRECTORY "
                        f"(limit {MAX_RECOGNIZED_FILES})"
                    )
                path = dir_path / entry.name
                try:
                    info = os.lstat(path)
                except OSError as exc:
                    raise ph.PlanHtmlError(f"cannot inspect {entry.name}: {exc}") from None
                if stat.S_ISLNK(info.st_mode):
                    raise ph.PlanHtmlError(f"refusing symlink in plan directory: {entry.name}")
                if not stat.S_ISREG(info.st_mode):
                    raise ph.PlanHtmlError(f"plan source is not a regular file: {entry.name}")
                if info.st_size > ph.MAX_SOURCE_BYTES:
                    raise ph.PlanHtmlError(
                        f"plan source is too large (limit {ph.MAX_SOURCE_BYTES} bytes): "
                        f"{entry.name}"
                    )
                found.append({
                    "name": entry.name,
                    "role": role,
                    "path": path,
                    "size": info.st_size,
                })
    except OSError as exc:
        raise ph.PlanHtmlError(f"cannot list DIRECTORY {dir_path}: {exc}") from None
    found.sort(key=lambda item: item["name"])
    return found


def _select_targets(entries: list[dict], series_names):
    if series_names is not None:
        by_name = {entry["name"]: entry for entry in entries}
        chosen = []
        for role, name in zip(STAGE_ROLES, series_names):
            if name not in by_name:
                raise ph.PlanHtmlError(f"--series {role} not found in DIRECTORY: {name}")
            chosen.append(by_name[name])
        chosen_names = {entry["name"] for entry in chosen}
        return chosen, [entry for entry in entries if entry["name"] not in chosen_names]

    stages = {role: [] for role in STAGE_ROLES}
    extras = []
    for entry in entries:
        if entry["role"] in stages:
            stages[entry["role"]].append(entry)
        else:
            extras.append(entry)
    counts = [len(stages[role]) for role in STAGE_ROLES]
    if all(counts) and any(count != 1 for count in counts):
        raise ph.PlanHtmlError(
            "ambiguous complete plan set in DIRECTORY; pass --series PRD.md SPEC.md WORKPLAN.md"
        )
    if all(count == 1 for count in counts):
        return [stages[role][0] for role in STAGE_ROLES], extras
    return None, entries


def _preflight_inputs(dir_path, entries, series_entries, standalone_entries, includes) -> None:
    if includes and series_entries is None:
        raise ph.PlanHtmlError(
            "--include is only supported for the Spec page of a series; "
            "provide a PRD, Spec and Workplan"
        )
    total = sum(entry["size"] for entry in entries)
    if series_entries is not None:
        for rel in includes:
            include_path, _ = ph._resolve_include(rel, dir_path)
            try:
                info = os.lstat(include_path)
            except OSError as exc:
                raise ph.PlanHtmlError(f"cannot inspect --include {rel}: {exc}") from None
            if stat.S_ISLNK(info.st_mode):
                raise ph.PlanHtmlError(f"--include path contains a symlink: {rel}")
            if not stat.S_ISREG(info.st_mode):
                raise ph.PlanHtmlError(f"--include is not a regular file: {rel}")
            if info.st_size > ph.MAX_SOURCE_BYTES:
                raise ph.PlanHtmlError(
                    f"--include is too large (limit {ph.MAX_SOURCE_BYTES} bytes): {rel}"
                )
            total += info.st_size
    ph._check_total(total)
    seen = {}
    for entry in (series_entries or []) + standalone_entries:
        out_name = ph._output_name(entry["path"])
        key = os.path.abspath(os.fspath(entry["path"].parent / out_name))
        if key in seen:
            raise ph.PlanHtmlError(
                f"output collision: {seen[key]} and {entry['name']} both map to {out_name}"
            )
        seen[key] = entry["name"]


def _standalone_page(entry: dict) -> dict:
    source_path, text, total = ph._read_source(str(entry["path"]))
    ph._check_total(total)
    rendered = ph._bounded_render_page(
        source_path, [(source_path.name, text)], ph._parse_contract(text)
    )
    return {
        "role_key": None,
        "arg": entry["name"],
        "path": source_path,
        "out_path": source_path.parent / ph._output_name(source_path),
        "rendered": rendered,
    }


def _render_pages(series_entries, standalone_entries, includes) -> list[dict]:
    pages = []
    total = 0

    def add(page: dict) -> None:
        nonlocal total
        total += len(page["rendered"])
        if total > MAX_RENDERED_BYTES:
            raise ph.PlanHtmlError(
                f"total rendered HTML is too large (limit {MAX_RENDERED_BYTES} bytes)"
            )
        pages.append(page)

    if series_entries is not None:
        prd, spec, workplan = series_entries
        for page in ph._series_prepare(
            str(prd["path"]), [spec["name"], workplan["name"]], includes
        ):
            add(page)
    for entry in standalone_entries:
        add(_standalone_page(entry))
    return pages


def _prepare_pages(dir_path: Path, series_names, includes) -> list[dict]:
    entries = _scan_directory(dir_path)
    series_entries, standalone_entries = _select_targets(entries, series_names)
    _preflight_inputs(dir_path, entries, series_entries, standalone_entries, includes)
    return _render_pages(series_entries, standalone_entries, includes)


def _output_mode(out_path: Path) -> int:
    try:
        info = os.lstat(out_path)
    except OSError as exc:
        raise ph.PlanHtmlError(f"cannot inspect output {out_path}: {exc}") from None
    if stat.S_ISLNK(info.st_mode):
        raise ph.PlanHtmlError(f"refusing to write output through a symlink: {out_path}")
    if not stat.S_ISREG(info.st_mode):
        raise ph.PlanHtmlError(f"output is not a regular file: {out_path}")
    return stat.S_IMODE(info.st_mode)


def _preflight_existing(pages: list[dict]) -> list[tuple[dict, int | None, bool, bytes | None]]:
    planned = []
    for page in pages:
        existing = ph._existing_output(page["out_path"], page["path"].name)
        if existing is None:
            planned.append((page, None, False, None))
        else:
            planned.append((
                page,
                _output_mode(page["out_path"]),
                existing == page["rendered"],
                ph._digest(existing),
            ))
        del existing
    return planned


def _verify_outputs(directory_arg, series_names, includes, prepared) -> None:
    try:
        fresh_pages = _prepare_pages(
            _resolved_directory(directory_arg), series_names, includes
        )
    except ph.PlanHtmlError as exc:
        raise _DriftError(f"plan sources changed during sync ({exc}); retry") from None
    prepared_map = {
        os.path.abspath(os.fspath(page["out_path"])): page["path"].name
        for page in prepared
    }
    fresh_map = {
        os.path.abspath(os.fspath(page["out_path"])): page for page in fresh_pages
    }
    if prepared_map != {key: page["path"].name for key, page in fresh_map.items()}:
        raise _DriftError("plan sources changed during sync; retry")
    for fresh in fresh_map.values():
        try:
            existing = ph._existing_output(fresh["out_path"], fresh["path"].name)
            private = existing is not None and _output_mode(fresh["out_path"]) == 0o600
        except ph.PlanHtmlError as exc:
            raise _DriftError(f"output changed during sync ({exc}); retry") from None
        if existing != fresh["rendered"] or not private:
            raise _DriftError("output changed during sync; retry")


def _sync_hint(directory_arg, series_names, includes) -> str:
    args = ["pm", "html-sync", directory_arg]
    if series_names is not None:
        args.extend(["--series", *series_names])
    for rel in includes:
        args.extend(["--include", rel])
    return shlex.join(args)


def _reconcile(directory_arg: str, series_names, includes, *, check: bool, capture=False):
    dir_path = _resolved_directory(directory_arg)
    start_state = _watch_state(dir_path, series_names, includes)
    pages = _prepare_pages(dir_path, series_names, includes)
    if not pages:
        if _watch_state(dir_path, series_names, includes) != start_state:
            raise _DriftError("plan directory changed during sync; retry")
        _say(f"Nothing to sync in {directory_arg}")
        return (0, start_state) if capture else 0

    planned = _preflight_existing(pages)
    hint = _sync_hint(directory_arg, series_names, includes)
    if check:
        if _watch_state(dir_path, series_names, includes) != start_state:
            raise _DriftError("plan directory changed during check; retry")
        failed = False
        for page, mode, matches, _digest in planned:
            label = page["path"].name
            if mode is None:
                message = (
                    f"Missing: {page['out_path']} has not been generated from current "
                    f"Markdown {label}; run {hint}"
                )
            elif not matches:
                message = (
                    f"Stale: {page['out_path']} does not match current Markdown {label}; "
                    f"run {hint}"
                )
            elif mode != 0o600:
                message = (
                    f"Stale: {page['out_path']} has mode {mode:04o} (expected 0600); "
                    f"run {hint}"
                )
            else:
                message = f"Current: {page['out_path']} matches current Markdown {label}"
            _say(message)
            failed = failed or mode is None or not matches or mode != 0o600
        code = 1 if failed else 0
        return (code, None) if capture else code

    needs_write = [
        item for item in planned if not (item[1] == 0o600 and item[2])
    ]
    if not needs_write:
        if _watch_state(dir_path, series_names, includes) != start_state:
            raise _DriftError("plan files changed during sync; retry")
        for page, _mode, _matches, _digest in planned:
            _say(
                f"Current: {page['out_path']} matches current Markdown "
                f"{page['path'].name}"
            )
        return (0, start_state) if capture else 0

    wrote = False
    for page, mode, matches, digest in planned:
        label = page["path"].name
        if mode == 0o600 and matches:
            _say(f"Current: {page['out_path']} matches current Markdown {label}")
            continue
        ph._atomic_write(
            page["out_path"],
            page["rendered"],
            replace=mode is not None,
            source_name=page["path"].name,
            expected_digest=digest,
        )
        wrote = True
        _say(f"Wrote {page['out_path']} (0600, self-contained Spanish HTML)")
    if wrote:
        snapshot = _watch_state(dir_path, series_names, includes) if capture else None
        _verify_outputs(directory_arg, series_names, includes, pages)
        return (0, snapshot) if capture else 0
    return (0, start_state) if capture else 0


def _lstat_sig(path: Path):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        return ("error", exc.errno)
    if stat.S_ISLNK(info.st_mode):
        return ("symlink", info.st_dev, info.st_ino, info.st_mtime_ns)
    return (
        stat.S_IFMT(info.st_mode), info.st_dev, info.st_ino, info.st_mtime_ns,
        info.st_ctime_ns, info.st_size, stat.S_IMODE(info.st_mode),
    )


def _include_sig(base: Path, rel: str):
    current = base
    sigs = []
    parts = Path(rel).parts
    for index, part in enumerate(parts):
        current = current / part
        if index == len(parts) - 1:
            sigs.append(_lstat_sig(current))
            break
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            sigs.append(("missing",))
            break
        except OSError as exc:
            sigs.append(("error", exc.errno))
            break
        if stat.S_ISLNK(info.st_mode):
            sigs.append(("symlink", info.st_dev, info.st_ino))
            break
        sigs.append((stat.S_IFMT(info.st_mode), info.st_dev, info.st_ino))
        if not stat.S_ISDIR(info.st_mode):
            break
    return tuple(sigs)


def _watch_state(dir_path: Path, series_names, includes):
    try:
        dir_path = _resolved_directory(os.fspath(dir_path))
        info = os.lstat(dir_path)
        dir_id = (stat.S_IFMT(info.st_mode), info.st_dev, info.st_ino)
        watched = set()
        overflow = False
        with os.scandir(dir_path) as entries:
            for entry in entries:
                if _classify_name(entry.name) is None:
                    continue
                if len(watched) >= MAX_RECOGNIZED_FILES:
                    overflow = True
                    break
                watched.add(entry.name)
    except (ph.PlanHtmlError, OSError) as exc:
        return ("dir-error", str(exc))
    if overflow:
        return ("overflow", dir_id)
    if series_names is not None:
        for name in series_names:
            watched.add(name)
    watched_sorted = sorted(watched)
    outputs = sorted({ph._output_name(Path(name)) for name in watched_sorted})
    return (
        "ok",
        dir_id,
        tuple((name, _lstat_sig(dir_path / name)) for name in watched_sorted),
        tuple((rel, _include_sig(dir_path, rel)) for rel in includes),
        tuple((name, _lstat_sig(dir_path / name)) for name in outputs),
    )


def _watch_interval() -> float:
    raw = os.environ.get("PM_HTML_SYNC_INTERVAL")
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if 0.01 <= value <= 60.0:
            return value
    return DEFAULT_WATCH_INTERVAL


def _run_watch_pass(directory_arg, series_names, includes):
    try:
        _, snapshot = _reconcile(
            directory_arg, series_names, includes, check=False, capture=True
        )
        return True, snapshot
    except _DriftError as exc:
        _say(f"ERROR: {exc}", err=True)
        return False, _RETRY
    except (ph.PlanHtmlError, OSError, UnicodeError, RecursionError) as exc:
        _say(f"ERROR: {exc}", err=True)
        return False, None


def _watch_step(directory_arg, series_names, includes, before):
    ok, result = _run_watch_pass(directory_arg, series_names, includes)
    if ok or result is _RETRY:
        return result
    return before


def _watch(directory_arg: str, series_names, includes) -> int:
    dir_path = _resolved_directory(directory_arg)
    interval = _watch_interval()
    _say(f"Watching {directory_arg} (Ctrl-C to stop)")
    try:
        before = _watch_state(dir_path, series_names, includes)
        state = _watch_step(directory_arg, series_names, includes, before)
        while True:
            time.sleep(interval)
            current = _watch_state(dir_path, series_names, includes)
            if state is not _RETRY and current == state:
                continue
            before = current
            state = _watch_step(directory_arg, series_names, includes, before)
    except KeyboardInterrupt:
        _say("Stopped watching.")
        return 0


def sync_command(directory_arg: str, series, includes, *, check: bool) -> int:
    return _reconcile(directory_arg, _validate_options(series, includes), includes, check=check)


def watch_command(directory_arg: str, series, includes) -> int:
    series_names = _validate_options(series, includes)
    try:
        return _watch(directory_arg, series_names, includes)
    except KeyboardInterrupt:
        return 0
