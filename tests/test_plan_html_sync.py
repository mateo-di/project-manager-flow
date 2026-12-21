"""CLI tests for `pm html-sync`: explicit-directory reconcile and foreground watch."""

import html
import os
import re
import signal
import stat
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PM = ROOT / "bin" / "pm"


class PlanHtmlSyncTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.work = self.root / "work"
        self.work.mkdir()
        self.plans = self.work / "plans"
        self.plans.mkdir()
        self.procs = []
        self.addCleanup(self._cleanup_procs)

    def _cleanup_procs(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass

    def _run_cli(self, command, args, timeout):
        return subprocess.run(
            [str(PM), command, *[str(a) for a in args]],
            capture_output=True,
            text=True,
            check=False,
            cwd=self.work,
            env={"HOME": str(self.home), "PATH": os.environ["PATH"]},
            timeout=timeout,
        )

    def run_pm(self, *args, timeout=25):
        return self._run_cli("html-sync", args, timeout)

    def run_html(self, *args, timeout=25):
        return self._run_cli("html", args, timeout)

    def write(self, relative, content):
        path = self.plans / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def read(self, relative):
        return (self.plans / relative).read_text(encoding="utf-8")

    def wait_for(self, predicate, message, timeout=30.0):
        deadline = time.time() + timeout
        last_error = None
        while time.time() < deadline:
            try:
                value = predicate()
                if value:
                    return value
            except (OSError, UnicodeError) as exc:  # files may be mid-replacement
                last_error = exc
            time.sleep(0.05)
        detail = f": {last_error}" if last_error else ""
        self.fail(f"timed out waiting for {message}{detail}")

    def start_watch(self, *args):
        index = len(self.procs)
        out_path = self.root / f"watch-{index}.out"
        err_path = self.root / f"watch-{index}.err"
        env = {
            "HOME": str(self.home),
            "PATH": os.environ["PATH"],
            "PM_HTML_SYNC_INTERVAL": "0.05",
        }
        with open(out_path, "w", encoding="utf-8") as out, open(
            err_path, "w", encoding="utf-8"
        ) as err:
            proc = subprocess.Popen(
                [str(PM), "html-sync", *[str(a) for a in args], "--watch"],
                cwd=self.work,
                env=env,
                stdout=out,
                stderr=err,
            )
        self.procs.append(proc)
        self.wait_for(lambda: "Watching" in out_path.read_text(), "watch startup message")
        return proc, out_path, err_path

    def stop_watch(self, proc, out_path, err_path):
        proc.send_signal(signal.SIGINT)
        try:
            code = proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
            self.fail("watch did not stop cleanly on Ctrl-C")
        out = out_path.read_text(encoding="utf-8")
        err = err_path.read_text(encoding="utf-8")
        self.assertEqual(0, code, out + err)
        self.assertNotIn("Traceback", out + err)
        return out, err

    # ── One-pass reconcile scope, naming and series ──────────────────────────

    def test_reconcile_recognized_files_only_and_incomplete_stages_standalone(self):
        self.write("README.md", "# Readme\n\nNo debe convertirse.\n")
        self.write("notes.md", "# Notas\n\nTampoco.\n")
        self.write("tasks.md", "# Tareas\n\nPlan inicial.\n")

        first = self.run_pm(self.plans)
        self.assertEqual(0, first.returncode, first.stderr)
        self.assertTrue((self.plans / "workplan.html").is_file())
        self.assertFalse((self.plans / "README.html").exists())
        self.assertFalse((self.plans / "notes.html").exists())
        self.assertNotIn('class="series-path"', self.read("workplan.html"))
        self.assertNotIn('class="pager-link', self.read("workplan.html"))

        self.write("design.md", "# Diseño\n\nEspecificación.\n")
        second = self.run_pm(self.plans)
        self.assertEqual(0, second.returncode, second.stderr)
        self.assertTrue((self.plans / "spec.html").is_file())
        self.assertNotIn('class="series-path"', self.read("spec.html"))
        self.assertNotIn('class="series-path"', self.read("workplan.html"))

        self.write("prd.md", "# PRD\n\nMotivo.\n")
        complete = self.run_pm(self.plans)
        self.assertEqual(0, complete.returncode, complete.stderr)
        for name in ("prd.html", "spec.html", "workplan.html"):
            with self.subTest(name=name):
                text = self.read(name)
                self.assertIn('class="series-path"', text)
                self.assertEqual(3, len(re.findall(r'class="doc-step(?: |")', text)))
                self.assertEqual(1, text.count('aria-current="page"'))
        self.assertIn('href="spec.html"', self.read("prd.html"))
        self.assertIn('href="workplan.html"', self.read("spec.html"))
        self.assertEqual(0, self.run_pm(self.plans, "--check").returncode)

        self.write("architecture.md", "# Arquitectura\n\nDecisiones.\n")
        self.write("testing-plan.md", "# Pruebas\n\nChequeos.\n")
        extra = self.run_pm(self.plans)
        self.assertEqual(0, extra.returncode, extra.stderr)
        self.assertTrue((self.plans / "architecture.html").is_file())
        self.assertTrue((self.plans / "testing-plan.html").is_file())
        self.assertNotIn('class="series-path"', self.read("architecture.html"))

    def test_does_not_recurse_into_subdirectories_by_default(self):
        self.write("sub/proposal.md", "# PRD anidado\n\nTexto.\n")
        self.write("sub/design.md", "# Spec anidada\n\nTexto.\n")
        self.write("sub/tasks.md", "# Plan anidado\n\nTexto.\n")
        self.write("README.md", "# Readme\n\nTexto.\n")
        p = self.run_pm(self.plans)
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertEqual([], list(self.plans.rglob("*.html")))

        self.write("prd.md", "# PRD raíz\n\nTexto.\n")
        p = self.run_pm(self.plans)
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertEqual(["prd.html"], sorted(path.name for path in self.plans.rglob("*.html")))
        self.assertNotIn('class="series-path"', self.read("prd.html"))

    def test_series_aliases_named_spec_and_linked_series(self):
        self.write("PROPOSAL.md", "# Propuesta\n\nContenido PRD.\n")
        self.write("spec-export.md", "# Spec con nombre\n\nContenido spec.\n")
        self.write("TASKS.md", "# Tareas\n\nContenido plan.\n")
        p = self.run_pm(self.plans)
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertTrue((self.plans / "prd.html").is_file())
        self.assertTrue((self.plans / "spec-export.html").is_file())
        self.assertTrue((self.plans / "workplan.html").is_file())
        self.assertIn('href="spec-export.html"', self.read("prd.html"))
        self.assertIn('href="prd.html"', self.read("spec-export.html"))
        self.assertIn("Contenido PRD.", self.read("prd.html"))
        self.assertIn("Contenido spec.", self.read("spec-export.html"))
        self.assertNotIn("Contenido spec.", self.read("prd.html"))
        self.assertEqual(0o600, stat.S_IMODE(os.stat(self.plans / "spec-export.html").st_mode))

    def test_explicit_series_disambiguates_multiple_specs_and_other_spec_standalone(self):
        self.write("PRD.md", "# PRD\n\nTexto.\n")
        self.write("spec-a.md", "# Spec A\n\nTexto A.\n")
        self.write("spec-b.md", "# Spec B\n\nTexto B.\n")
        self.write("workplan.md", "# Plan\n\nTexto.\n")

        ambiguous = self.run_pm(self.plans)
        self.assertEqual(1, ambiguous.returncode)
        self.assertIn("ambiguous", (ambiguous.stdout + ambiguous.stderr).lower())
        self.assertEqual([], list(self.plans.glob("*.html")))

        selected = self.run_pm(
            self.plans, "--series", "PRD.md", "spec-a.md", "workplan.md"
        )
        self.assertEqual(0, selected.returncode, selected.stderr)
        self.assertIn('href="spec-a.html"', self.read("prd.html"))
        self.assertTrue((self.plans / "spec-b.html").is_file())
        self.assertNotIn('class="series-path"', self.read("spec-b.html"))

        bad_traversal = self.run_pm(
            self.plans, "--series", "../plans/PRD.md", "spec-a.md", "workplan.md"
        )
        self.assertEqual(1, bad_traversal.returncode)
        bad_subdir = self.run_pm(
            self.plans, "--series", "./PRD.md", "spec-a.md", "workplan.md"
        )
        self.assertEqual(1, bad_subdir.returncode)
        bad_role = self.run_pm(
            self.plans, "--series", "design.md", "spec-a.md", "workplan.md"
        )
        self.assertEqual(1, bad_role.returncode)
        missing = self.run_pm(
            self.plans, "--series", "proposal.md", "spec-a.md", "workplan.md"
        )
        self.assertEqual(1, missing.returncode)

    # ── Fail closed: collisions, foreign outputs and check mode ──────────────

    def test_fail_closed_on_collisions_foreign_outputs_and_no_clobber(self):
        self.write("prd.md", "# PRD\n\nTexto.\n")
        self.write("proposal.md", "# Propuesta\n\nTexto.\n")
        self.write("architecture.md", "# Arquitectura\n\nTexto.\n")
        collision = self.run_pm(self.plans)
        self.assertEqual(1, collision.returncode)
        combined = (collision.stdout + collision.stderr).lower()
        self.assertIn("collision", combined)
        self.assertEqual([], list(self.plans.glob("*.html")))

        self.plans.joinpath("proposal.md").unlink()
        (self.plans / "spec-a.md").write_text("# A\n\nA.\n", encoding="utf-8")
        (self.plans / "spec-b.md").write_text("# B\n\nB.\n", encoding="utf-8")
        self.write("workplan.md", "# Plan\n\nTexto.\n")
        ambiguous = self.run_pm(self.plans)
        self.assertEqual(1, ambiguous.returncode)
        self.assertEqual([], list(self.plans.glob("*.html")))
        (self.plans / "spec-b.md").unlink()

        self.write("README.md", "# Readme\n")
        foreign = self.write("prd.html", "<html>documento ajeno</html>\n")
        self.write("prd.md", "# PRD\n\nTexto.\n")
        refused = self.run_pm(self.plans)
        self.assertEqual(1, refused.returncode)
        self.assertEqual("<html>documento ajeno</html>\n", foreign.read_text(encoding="utf-8"))
        self.assertFalse((self.plans / "architecture.html").exists())

        check_foreign = self.run_pm(self.plans, "--check")
        self.assertEqual(1, check_foreign.returncode)
        self.assertEqual("<html>documento ajeno</html>\n", foreign.read_text(encoding="utf-8"))

    def test_check_reports_missing_stale_invalid_and_never_writes(self):
        self.write("prd.md", "# PRD\n\nVersion 1.\n")
        self.write("design.md", "# Spec\n\nVersion 1.\n")
        self.write("workplan.md", "# Plan\n\nVersion 1.\n")

        missing = self.run_pm(self.plans, "--check")
        self.assertEqual(1, missing.returncode)
        self.assertIn("Missing", missing.stdout + missing.stderr)
        self.assertEqual([], list(self.plans.glob("*.html")))

        made = self.run_pm(self.plans)
        self.assertEqual(0, made.returncode, made.stderr)
        current = self.run_pm(self.plans, "--check")
        self.assertEqual(0, current.returncode, current.stdout + current.stderr)
        self.assertIn("Current", current.stdout)
        before = (self.plans / "spec.html").read_bytes()

        self.write("design.md", "# Spec\n\nVersion 2.\n")
        stale = self.run_pm(self.plans, "--check")
        self.assertEqual(1, stale.returncode)
        self.assertIn("Stale", stale.stdout + stale.stderr)
        self.assertEqual(before, (self.plans / "spec.html").read_bytes())

        self.write("workplan.md", "# Plan\n\n```pm-flow\n{not json}\n```\n")
        invalid_check = self.run_pm(self.plans, "--check")
        self.assertEqual(1, invalid_check.returncode)
        self.assertIn("ERROR", invalid_check.stderr)
        invalid_sync = self.run_pm(self.plans)
        self.assertEqual(1, invalid_sync.returncode)
        self.assertIn("Version 1.", self.read("workplan.html"))

    def test_sync_skips_unchanged_outputs_and_rechecks_fresh_sources(self):
        self.write("prd.md", "# PRD\n\nVersion 1.\n")
        self.write("design.md", "# Spec\n\nVersion 1.\n")
        self.write("workplan.md", "# Plan\n\nVersion 1.\n")
        self.assertEqual(0, self.run_pm(self.plans).returncode)
        names = ("prd.html", "spec.html", "workplan.html")
        first_stats = {
            name: (os.stat(self.plans / name).st_mtime_ns, os.stat(self.plans / name).st_ino)
            for name in names
        }
        time.sleep(0.05)
        again = self.run_pm(self.plans)
        self.assertEqual(0, again.returncode, again.stderr)
        for name in names:
            with self.subTest(name=name):
                info = os.stat(self.plans / name)
                self.assertEqual(first_stats[name], (info.st_mtime_ns, info.st_ino))
                self.assertIn("Current", again.stdout)

        self.write("prd.md", "# PRD\n\nVersion 2.\n")
        updated = self.run_pm(self.plans)
        self.assertEqual(0, updated.returncode, updated.stderr)
        self.assertIn("Version 2.", self.read("prd.html"))
        self.assertIn("Wrote", updated.stdout)

        # A manually altered generated HTML is detected and re-rendered from fresh sources.
        prd_html = self.plans / "prd.html"
        expected = prd_html.read_bytes()
        prd_html.write_text(prd_html.read_text(encoding="utf-8") + " ", encoding="utf-8")
        stale = self.run_pm(self.plans, "--check")
        self.assertEqual(1, stale.returncode)
        self.assertIn("Stale", stale.stdout)
        self.assertEqual(0, self.run_pm(self.plans).returncode)
        self.assertEqual(expected, prd_html.read_bytes())
        self.assertEqual(0, self.run_pm(self.plans, "--check").returncode)

    def test_check_flags_matching_0644_html_and_sync_restores_0600(self):
        self.write("prd.md", "# PRD\n\nTexto.\n")
        self.assertEqual(0, self.run_pm(self.plans).returncode)
        out = self.plans / "prd.html"
        content = out.read_bytes()
        self.assertEqual(0o600, stat.S_IMODE(os.stat(out).st_mode))

        os.chmod(out, 0o644)
        check = self.run_pm(self.plans, "--check")
        self.assertEqual(1, check.returncode)
        self.assertIn("Stale", check.stdout)
        self.assertIn("0644", check.stdout)
        self.assertEqual(0o644, stat.S_IMODE(os.stat(out).st_mode))
        self.assertEqual(content, out.read_bytes())

        restored = self.run_pm(self.plans)
        self.assertEqual(0, restored.returncode, restored.stderr)
        self.assertIn("Wrote", restored.stdout)
        self.assertEqual(0o600, stat.S_IMODE(os.stat(out).st_mode))
        self.assertEqual(content, out.read_bytes())
        self.assertEqual(0, self.run_pm(self.plans, "--check").returncode)

    def test_rejects_oversized_sets_preflight(self):
        many = self.work / "many"
        many.mkdir()
        for index in range(65):
            (many / f"spec-{index:02d}.md").write_text("# S\n", encoding="utf-8")
        count = self.run_pm(many)
        self.assertEqual(1, count.returncode)
        self.assertIn("too many recognized", count.stderr)
        self.assertEqual([], list(many.glob("*.html")))

        over = self.work / "over"
        over.mkdir()
        (over / "prd.md").write_bytes(b"a" * (2 * 1024 * 1024))
        (over / "design.md").write_bytes(b"a" * (2 * 1024 * 1024))
        (over / "workplan.md").write_bytes(b"a" * 1024)
        total = self.run_pm(over)
        self.assertEqual(1, total.returncode)
        self.assertIn("total input Markdown is too large", total.stderr)
        self.assertEqual([], list(over.glob("*.html")))

        with_include = self.work / "with-include"
        with_include.mkdir()
        (with_include / "prd.md").write_bytes(b"a" * (1536 * 1024))
        (with_include / "design.md").write_bytes(b"a" * (1024 * 1024))
        (with_include / "workplan.md").write_bytes(b"a" * (1024 * 1024))
        (with_include / "extra").mkdir()
        (with_include / "extra" / "spec.md").write_bytes(b"a" * (1024 * 1024))
        too_big = self.run_pm(with_include, "--include", "extra/spec.md")
        self.assertEqual(1, too_big.returncode)
        self.assertIn("total input Markdown is too large", too_big.stderr)
        self.assertEqual([], list(with_include.glob("*.html")))

        rendered = self.work / "rendered"
        rendered.mkdir()
        for index in range(8):
            (rendered / f"spec-{index}.md").write_bytes(b"&" * 500_000)
        aggregate = self.run_pm(rendered, timeout=90)
        self.assertEqual(1, aggregate.returncode)
        self.assertIn("total rendered HTML is too large", aggregate.stderr)
        self.assertEqual([], list(rendered.glob("*.html")))

    def test_concurrent_drift_after_write_is_an_error_and_watch_retries(self):
        from unittest.mock import patch

        from pmflow import plan_html, plan_sync

        self.write("prd.md", "# PRD\n\nVersion 1.\n")
        real_write = plan_html._atomic_write

        def write_then_edit_source(path, data, **kwargs):
            real_write(path, data, **kwargs)
            (self.plans / "prd.md").write_text(
                "# PRD\n\nVersion 2 concurrent.\n", encoding="utf-8"
            )

        with redirect_stdout(StringIO()), patch.object(
            plan_sync.ph, "_atomic_write", side_effect=write_then_edit_source
        ), self.assertRaises(plan_html.PlanHtmlError) as captured:
            plan_sync.sync_command(str(self.plans), None, [], check=False)
        self.assertIn("changed during sync", str(captured.exception))

        self.write("prd.md", "# PRD\n\nVersion 3.\n")

        def write_then_replace_output(path, data, **kwargs):
            real_write(path, data, **kwargs)
            path.write_text("<html>reemplazado</html>\n", encoding="utf-8")

        with redirect_stdout(StringIO()), patch.object(
            plan_sync.ph, "_atomic_write", side_effect=write_then_replace_output
        ), self.assertRaises(plan_html.PlanHtmlError) as captured:
            plan_sync.sync_command(str(self.plans), None, [], check=False)
        self.assertIn("output changed during sync", str(captured.exception))

        empty = self.work / "empty-watch"
        empty.mkdir()
        calls = []

        def fake_reconcile(directory_arg, series_names, includes, *, check, capture=False):
            calls.append((check, capture))
            if len(calls) == 1:
                raise plan_sync._DriftError("output changed during sync; retry")
            return 0, ("settled",)

        def fake_sleep(_interval):
            if len(calls) >= 2:
                raise KeyboardInterrupt

        with redirect_stderr(StringIO()), patch.object(
            plan_sync, "_reconcile", side_effect=fake_reconcile
        ), patch.object(plan_sync.time, "sleep", side_effect=fake_sleep), patch.object(
            plan_sync, "_say"
        ):
            code = plan_sync._watch(str(empty), None, [])
        self.assertEqual(0, code)
        self.assertEqual(2, len(calls))

    def test_relative_tilde_named_paths_stay_local_for_sync_and_series(self):
        local_sync = self.work / "~" / "plans"
        local_sync.mkdir(parents=True)
        home_sync = self.home / "plans"
        home_sync.mkdir(parents=True)
        (local_sync / "prd.md").write_text("# Local\n\nContenido local.\n", encoding="utf-8")
        home_prd = home_sync / "prd.md"
        home_prd.write_text("# HOME\n\nNo debe usarse.\n", encoding="utf-8")
        p = self.run_pm("./~/plans")
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertIn("Contenido local.", (local_sync / "prd.html").read_text(encoding="utf-8"))
        self.assertFalse((home_sync / "prd.html").exists())
        self.assertEqual(["prd.md"], sorted(path.name for path in home_sync.iterdir()))
        self.assertIn("No debe usarse.", home_prd.read_text(encoding="utf-8"))

        local_series = self.work / "~" / "series"
        local_series.mkdir(parents=True)
        (local_series / "PRD.md").write_text("# PRD local\n\nLocal PRD.\n", encoding="utf-8")
        (local_series / "design.md").write_text("# Spec local\n\nLocal Spec.\n", encoding="utf-8")
        (local_series / "tasks.md").write_text("# Plan local\n\nLocal Plan.\n", encoding="utf-8")
        home_series = self.home / "series"
        home_series.mkdir(parents=True)
        for name in ("PRD.md", "design.md", "tasks.md"):
            (home_series / name).write_text(f"# HOME {name}\n\nAjeno.\n", encoding="utf-8")
        series = self.run_html("./~/series/PRD.md", "--series", "design.md", "tasks.md")
        self.assertEqual(0, series.returncode, series.stderr)
        self.assertIn("Local PRD.", (local_series / "prd.html").read_text(encoding="utf-8"))
        self.assertIn("Local Spec.", (local_series / "spec.html").read_text(encoding="utf-8"))
        self.assertIn("Local Plan.", (local_series / "workplan.html").read_text(encoding="utf-8"))
        self.assertEqual(
            ["PRD.md", "design.md", "tasks.md"],
            sorted(path.name for path in home_series.iterdir()),
        )

        leading = self.run_html("~/series/PRD.md", "--series", "design.md", "tasks.md")
        self.assertEqual(1, leading.returncode)
        self.assertIn("PRD directory", leading.stderr)
        self.assertEqual(
            ["PRD.md", "design.md", "tasks.md"],
            sorted(path.name for path in home_series.iterdir()),
        )

    def test_atomic_write_rechecks_ownership_and_version_before_publish(self):
        from unittest.mock import patch

        from pmflow import plan_html, plan_sync

        real_fsync = os.fsync

        def prepare_dir(name):
            folder = self.work / name
            folder.mkdir()
            (folder / "prd.md").write_text("# PRD\n\nVersion 1.\n", encoding="utf-8")
            self.assertEqual(0, self.run_pm(folder).returncode)
            old = (folder / "prd.html").read_bytes()
            (folder / "prd.md").write_text("# PRD\n\nVersion 2.\n", encoding="utf-8")
            return folder, folder / "prd.html", old

        for label, replacement in (
            ("foreign", lambda path, old: path.write_text("<html>ajeno</html>\n", encoding="utf-8")),
            ("version", lambda path, old: path.write_bytes(old + b" ")),
        ):
            with self.subTest(case=label):
                folder, out, old = prepare_dir(f"sync-{label}")
                replaced = {"done": False}

                def fsync_then_replace(fd, out=out, old=old, replacement=replacement, replaced=replaced):
                    real_fsync(fd)
                    if not replaced["done"]:
                        replaced["done"] = True
                        replacement(out, old)

                with redirect_stdout(StringIO()), patch.object(
                    plan_sync.ph.os, "fsync", side_effect=fsync_then_replace
                ), self.assertRaises(plan_html.PlanHtmlError) as captured:
                    plan_sync.sync_command(str(folder), None, [], check=False)
                self.assertIn("overwrite", str(captured.exception).lower())
                self.assertNotEqual((out.read_bytes()), old)
                self.assertEqual([], list(folder.glob(".pm-html-*")))

        manual = self.work / "manual"
        manual.mkdir()
        (manual / "prd.md").write_text("# PRD\n\nVersion 1.\n", encoding="utf-8")
        self.assertEqual(0, self.run_html(str(manual / "prd.md")).returncode)
        manual_out = manual / "prd.html"
        (manual / "prd.md").write_text("# PRD\n\nVersion 2.\n", encoding="utf-8")

        def foreign_after_fsync(fd):
            real_fsync(fd)
            manual_out.write_text("<html>ajeno manual</html>\n", encoding="utf-8")

        with redirect_stdout(StringIO()), patch.object(
            plan_html.os, "fsync", side_effect=foreign_after_fsync
        ), self.assertRaises(plan_html.PlanHtmlError) as captured:
            plan_html.render_command(str(manual / "prd.md"), [], False)
        self.assertIn("overwrite", str(captured.exception).lower())
        self.assertEqual("<html>ajeno manual</html>\n", manual_out.read_text(encoding="utf-8"))
        self.assertEqual([], list(manual.glob(".pm-html-*")))

        series = self.work / "series-manual"
        series.mkdir()
        (series / "PRD.md").write_text("# PRD\n\nVersion 1.\n", encoding="utf-8")
        (series / "design.md").write_text("# Spec\n\nSpec.\n", encoding="utf-8")
        (series / "tasks.md").write_text("# Plan\n\nPlan.\n", encoding="utf-8")
        self.assertEqual(
            0,
            self.run_html(str(series / "PRD.md"), "--series", "design.md", "tasks.md").returncode,
        )
        series_out = series / "prd.html"
        (series / "PRD.md").write_text("# PRD\n\nVersion 2.\n", encoding="utf-8")

        def series_foreign_after_fsync(fd):
            real_fsync(fd)
            series_out.write_text("<html>ajeno series</html>\n", encoding="utf-8")

        with redirect_stdout(StringIO()), patch.object(
            plan_html.os, "fsync", side_effect=series_foreign_after_fsync
        ), self.assertRaises(plan_html.PlanHtmlError) as captured:
            plan_html.render_command(
                str(series / "PRD.md"), [], False, series=["design.md", "tasks.md"]
            )
        self.assertIn("overwrite", str(captured.exception).lower())
        self.assertEqual("<html>ajeno series</html>\n", series_out.read_text(encoding="utf-8"))
        self.assertEqual([], list(series.glob(".pm-html-*")))

    def test_check_and_no_write_sync_detect_atomic_save_after_render(self):
        from unittest.mock import patch

        from pmflow import plan_html, plan_sync

        self.write("prd.md", "# PRD\n\nVersion 1.\n")
        self.assertEqual(0, self.run_pm(self.plans).returncode)
        out = self.plans / "prd.html"
        expected = out.read_bytes()
        real_prepare = plan_sync._prepare_pages

        def prepare_then_atomic_save(dir_path, series_names, includes):
            pages = real_prepare(dir_path, series_names, includes)
            temp = self.plans / ".prd.tmp"
            temp.write_text("# PRD\n\nVersion 2 atómica.\n", encoding="utf-8")
            os.replace(temp, self.plans / "prd.md")
            return pages

        with redirect_stdout(StringIO()), patch.object(
            plan_sync, "_prepare_pages", side_effect=prepare_then_atomic_save
        ), self.assertRaises(plan_html.PlanHtmlError) as captured:
            plan_sync.sync_command(str(self.plans), None, [], check=True)
        self.assertIn("during check", str(captured.exception))
        self.assertEqual(expected, out.read_bytes())

        self.write("prd.md", "# PRD\n\nVersion 1.\n")
        output = StringIO()
        with redirect_stdout(output), patch.object(
            plan_sync, "_prepare_pages", side_effect=prepare_then_atomic_save
        ), self.assertRaises(plan_html.PlanHtmlError) as captured:
            plan_sync.sync_command(str(self.plans), None, [], check=False)
        self.assertIn("during sync", str(captured.exception))
        self.assertNotIn("Current", output.getvalue())
        self.assertEqual(expected, out.read_bytes())

    def test_sync_excerpt_and_labels_preserve_identifiers_operators_and_literals(self):
        self.write(
            "prd.md",
            "# Plan fiel\n\n"
            "Reintentar si retry_count >= 3 en C# con * y ~; "
            "usar `retry_count` y **negrita**.\n\n"
            "## Detalle\n\n"
            "| retry_count >= 3 | C# | * | ~ |\n"
            "| --- | --- | --- | --- |\n"
            "| a | b | c | d |\n",
        )
        self.assertEqual(0, self.run_pm(self.plans).returncode)
        text = self.read("prd.html")
        match = re.search(r'<p class="lead-text">(.*?)</p>', text, re.DOTALL)
        self.assertIsNotNone(match)
        lead = html.unescape(match.group(1))
        self.assertIn("retry_count >= 3", lead)
        self.assertNotIn("retrycount", lead)
        self.assertIn("C#", lead)
        self.assertIn("*", lead)
        self.assertIn("~", lead)
        self.assertIn("negrita", lead)
        self.assertNotIn("**", lead)
        self.assertNotIn("`", lead)
        self.assertIn('data-label="retry_count &gt;= 3"', text)
        self.assertIn('data-label="C#"', text)
        self.assertIn('data-label="*"', text)
        self.assertIn('data-label="~"', text)

    # ── Includes and safety ──────────────────────────────────────────────────

    def test_includes_only_attach_to_series_spec_and_reject_bad_paths(self):
        self.write("PRD.md", "# PRD\n\nTexto PRD.\n")
        self.write("design.md", "# Diseño\n\nTexto diseño.\n")
        self.write("workplan.md", "# Plan\n\nTexto plan.\n")
        self.write("specs/foo/spec.md", "# Foo\n\nIncluido foo.\n")
        self.write("specs/bar/spec.md", "# Bar\n\nIncluido bar.\n")
        args = (
            self.plans,
            "--include", "specs/foo/spec.md",
            "--include", "specs/bar/spec.md",
        )
        made = self.run_pm(*args)
        self.assertEqual(0, made.returncode, made.stderr)
        self.assertIn("Incluido foo.", self.read("spec.html"))
        self.assertIn("Incluido bar.", self.read("spec.html"))
        self.assertNotIn("Incluido foo.", self.read("prd.html"))
        self.assertNotIn("Incluido foo.", self.read("workplan.html"))
        self.assertEqual(0, self.run_pm(*args, "--check").returncode)

        (self.plans / "specs/foo/spec.md").write_text(
            "# Foo\n\nIncluido foo actualizado.\n", encoding="utf-8"
        )
        stale = self.run_pm(*args, "--check")
        self.assertEqual(1, stale.returncode)
        self.assertIn("Stale", stale.stdout + stale.stderr)
        spec_before = (self.plans / "spec.html").read_bytes()
        prd_stat = (os.stat(self.plans / "prd.html").st_mtime_ns, os.stat(self.plans / "prd.html").st_ino)
        workplan_stat = (
            os.stat(self.plans / "workplan.html").st_mtime_ns,
            os.stat(self.plans / "workplan.html").st_ino,
        )
        self.assertEqual(spec_before, (self.plans / "spec.html").read_bytes())
        updated = self.run_pm(*args)
        self.assertEqual(0, updated.returncode, updated.stderr)
        self.assertIn("Incluido foo actualizado.", self.read("spec.html"))
        self.assertEqual(
            prd_stat,
            (os.stat(self.plans / "prd.html").st_mtime_ns, os.stat(self.plans / "prd.html").st_ino),
        )
        self.assertEqual(
            workplan_stat,
            (
                os.stat(self.plans / "workplan.html").st_mtime_ns,
                os.stat(self.plans / "workplan.html").st_ino,
            ),
        )

        # Includes are rejected when no series Spec page exists.
        standalone = self.work / "standalone"
        standalone.mkdir()
        (standalone / "prd.md").write_text("# PRD\n\nTexto.\n", encoding="utf-8")
        (standalone / "extra.md").write_text("# Extra\n\nTexto.\n", encoding="utf-8")
        rejected = self.run_pm(standalone, "--include", "extra.md")
        self.assertEqual(1, rejected.returncode)
        self.assertFalse((standalone / "prd.html").exists())
        self.assertFalse((standalone / "extra.html").exists())

        bad_args = (
            (str(self.plans), "--include", "../outside.md"),
            (str(self.plans), "--include", str(self.plans / "specs/foo/spec.md")),
            (str(self.plans), "--include", "specs/missing/spec.md"),
            (str(self.plans), "--include", "specs/foo/other.txt"),
            (str(self.plans), "--include", "design.md"),
        )
        for bad in bad_args:
            with self.subTest(args=bad):
                before = (self.plans / "spec.html").read_bytes()
                p = self.run_pm(*bad)
                self.assertEqual(1, p.returncode)
                self.assertEqual(before, (self.plans / "spec.html").read_bytes())

    def test_rejects_symlinks_special_files_and_bad_directories(self):
        outside = self.root / "outside.md"
        outside.write_text("# Fuera\n\nNo leer.\n", encoding="utf-8")

        linked_dir = self.work / "linked"
        linked_dir.symlink_to(self.plans)
        direct = self.write("prd.md", "# PRD\n\nTexto.\n")
        p = self.run_pm(linked_dir)
        self.assertEqual(1, p.returncode)
        self.assertFalse((self.plans / "prd.html").exists())
        direct.unlink()

        (self.plans / "prd.md").symlink_to(outside)
        p = self.run_pm(self.plans)
        self.assertEqual(1, p.returncode)
        self.assertIn("symlink", (p.stdout + p.stderr).lower())
        self.assertFalse((self.plans / "prd.html").exists())
        (self.plans / "prd.md").unlink()

        fifo = self.plans / "prd.md"
        os.mkfifo(fifo)
        try:
            p = self.run_pm(self.plans)
            self.assertEqual(1, p.returncode)
            self.assertFalse((self.plans / "prd.html").exists())
        finally:
            fifo.unlink()

        self.write("design.md", "# Spec\n\nTexto.\n")
        self.write("workplan.md", "# Plan\n\nTexto.\n")
        self.write("PRD.md", "# PRD\n\nTexto.\n")
        (self.plans / "spec-link.md").symlink_to(outside)
        p = self.run_pm(self.plans)
        self.assertEqual(1, p.returncode)
        self.assertFalse((self.plans / "prd.html").exists())
        self.assertFalse((self.plans / "spec-link.html").exists())

        missing = self.run_pm(self.work / "missing")
        self.assertEqual(1, missing.returncode)
        not_dir = self.write("README.md", "# Readme\n")
        file_arg = self.run_pm(not_dir)
        self.assertEqual(1, file_arg.returncode)

    # ── Watch mode ───────────────────────────────────────────────────────────

    def test_watch_creates_edits_detects_atomic_replace_and_stops_on_sigint(self):
        proc, out_path, err_path = self.start_watch(self.plans)
        self.write("prd.md", "# PRD\n\nVersion 1.\n")
        self.wait_for(lambda: (self.plans / "prd.html").is_file(), "initial prd.html")
        self.assertIn("Version 1.", self.read("prd.html"))
        self.assertNotIn('class="series-path"', self.read("prd.html"))

        self.write("prd.md", "# PRD\n\nVersion 2.\n")
        self.wait_for(lambda: "Version 2." in self.read("prd.html"), "edited prd.html")

        self.write("design.md", "# Spec\n\nSpec v1.\n")
        self.write("workplan.md", "# Plan\n\nPlan v1.\n")
        self.wait_for(
            lambda: (self.plans / "spec.html").is_file()
            and (self.plans / "workplan.html").is_file()
            and 'class="series-path"' in self.read("prd.html"),
            "series transition",
        )

        replacement = self.plans / ".workplan.tmp"
        replacement.write_text("# Plan\n\nPlan v2 atomic.\n", encoding="utf-8")
        os.replace(replacement, self.plans / "workplan.md")
        self.wait_for(
            lambda: "Plan v2 atomic." in self.read("workplan.html"), "atomic replace output"
        )

        self.write("architecture.md", "# Arquitectura\n\nNuevo.\n")
        self.wait_for(
            lambda: (self.plans / "architecture.html").is_file(), "created architecture.html"
        )
        self.write("README.md", "# Readme editado\n\nNo corresponde.\n")
        self.assertFalse((self.plans / "README.html").exists())

        expected = self.read("prd.html")
        (self.plans / "prd.html").write_text(expected + " ", encoding="utf-8")
        self.wait_for(lambda: self.read("prd.html") == expected, "tampered output restored")

        before = os.stat(self.plans / "prd.html").st_mtime_ns
        time.sleep(0.6)
        self.assertEqual(before, os.stat(self.plans / "prd.html").st_mtime_ns)
        self.assertIsNone(proc.poll())

        out, _err = self.stop_watch(proc, out_path, err_path)
        self.assertIn("Stopped watching.", out)

    def test_watch_reports_errors_and_recovers_when_corrected(self):
        self.write("prd.md", "# PRD\n\nBuen PRD.\n")
        self.write("design.md", "# Spec\n\nBuena spec.\n")
        self.write("workplan.md", "# Plan\n\n```pm-flow\n{roto\n```\n")
        proc, out_path, err_path = self.start_watch(self.plans)
        self.wait_for(
            lambda: "ERROR" in err_path.read_text(encoding="utf-8"), "watch error output"
        )
        self.assertFalse((self.plans / "prd.html").exists())
        self.assertIsNone(proc.poll())

        self.write("workplan.md", "# Plan\n\nPlan corregido.\n")
        self.wait_for(
            lambda: (self.plans / "workplan.html").is_file()
            and "Plan corregido." in self.read("workplan.html"),
            "recovered workplan.html",
        )
        self.assertTrue((self.plans / "prd.html").is_file())
        self.assertTrue((self.plans / "spec.html").is_file())

        previous = self.read("prd.html")
        self.write("prd.md", "# PRD\n\n```pm-flow\n[invalido\n```\n")
        self.wait_for(
            lambda: err_path.read_text(encoding="utf-8").count("ERROR") >= 2,
            "second watch error",
        )
        self.assertEqual(previous, (self.plans / "prd.html").read_text(encoding="utf-8"))
        self.write("prd.md", "# PRD\n\nPRD recuperado.\n")
        self.wait_for(
            lambda: "PRD recuperado." in self.read("prd.html"), "recovered prd.html"
        )
        self.assertIsNone(proc.poll())
        self.stop_watch(proc, out_path, err_path)

    def test_watch_tracks_explicit_includes_and_recovers_missing_include(self):
        self.write("PRD.md", "# PRD\n\nTexto.\n")
        self.write("design.md", "# Spec\n\nTexto.\n")
        self.write("workplan.md", "# Plan\n\nTexto.\n")
        proc, out_path, err_path = self.start_watch(
            self.plans, "--include", "specs/export/spec.md"
        )
        self.wait_for(
            lambda: "ERROR" in err_path.read_text(encoding="utf-8"),
            "missing include error",
        )
        self.assertFalse((self.plans / "spec.html").exists())

        self.write("specs/export/spec.md", "# Export\n\nContenido incluido v1.\n")
        self.wait_for(
            lambda: (self.plans / "spec.html").is_file()
            and "Contenido incluido v1." in self.read("spec.html"),
            "include recovery",
        )
        self.assertIn("Contenido incluido v1.", self.read("spec.html"))
        self.assertNotIn("Contenido incluido v1.", self.read("prd.html"))

        included = self.plans / "specs/export/spec.md"
        replacement = self.plans / "specs/export/.spec.tmp"
        replacement.write_text("# Export\n\nContenido incluido v2.\n", encoding="utf-8")
        os.replace(replacement, included)
        self.wait_for(
            lambda: "Contenido incluido v2." in self.read("spec.html"),
            "atomic include update",
        )
        self.assertIsNone(proc.poll())
        self.stop_watch(proc, out_path, err_path)

    def test_watch_series_example_keeps_include_on_named_spec(self):
        self.write("PRD.md", "# PRD\n\nMotivo.\n")
        self.write("spec-export.md", "# Spec export\n\nContrato.\n")
        self.write("workplan.md", "# Plan\n\nTareas.\n")
        self.write("specs/export/spec.md", "# Export input\n\nIncluido solo en Spec.\n")
        proc, out_path, err_path = self.start_watch(
            self.plans,
            "--series", "PRD.md", "spec-export.md", "workplan.md",
            "--include", "specs/export/spec.md",
        )
        self.wait_for(
            lambda: all(
                (self.plans / name).is_file()
                for name in ("prd.html", "spec-export.html", "workplan.html")
            ),
            "explicit series outputs",
        )
        self.assertIn('href="spec-export.html"', self.read("prd.html"))
        self.assertIn("Incluido solo en Spec.", self.read("spec-export.html"))
        self.assertNotIn("Incluido solo en Spec.", self.read("prd.html"))
        self.assertNotIn("Incluido solo en Spec.", self.read("workplan.html"))

        (self.plans / "specs/export/spec.md").write_text(
            "# Export input\n\nIncluido actualizado.\n", encoding="utf-8"
        )
        self.wait_for(
            lambda: "Incluido actualizado." in self.read("spec-export.html"),
            "explicit include update",
        )
        self.assertNotIn("Incluido actualizado.", self.read("prd.html"))
        self.stop_watch(proc, out_path, err_path)

    def test_empty_watch_then_proposal_design_tasks_creates_linked_series(self):
        proc, out_path, err_path = self.start_watch(self.plans)
        self.write("proposal.md", "# Propuesta\n\nContenido PRD.\n")
        self.write("design.md", "# Diseño\n\nContenido Spec.\n")
        self.write("tasks.md", "# Tareas\n\nContenido Plan.\n")
        self.wait_for(
            lambda: all(
                (self.plans / name).is_file()
                for name in ("prd.html", "spec.html", "workplan.html")
            ),
            "empty-directory series creation",
        )
        for name in ("prd.html", "spec.html", "workplan.html"):
            with self.subTest(name=name):
                text = self.read(name)
                self.assertIn('class="series-path"', text)
                self.assertEqual(3, len(re.findall(r'class="doc-step(?: |")', text)))
        self.assertIn("Contenido PRD.", self.read("prd.html"))
        self.assertIn("Contenido Spec.", self.read("spec.html"))
        self.assertIn("Contenido Plan.", self.read("workplan.html"))
        self.stop_watch(proc, out_path, err_path)
        self.assertEqual(0, self.run_pm(self.plans, "--check").returncode)

    def test_watch_keeps_pre_attempt_signature_on_coincident_pass_and_ordinary_error(self):
        from unittest.mock import patch

        from pmflow import plan_html, plan_sync

        self.write("prd.md", "# PRD\n\nVersion 1.\n")
        self.assertEqual(0, self.run_pm(self.plans).returncode)
        out = self.plans / "prd.html"
        real_preflight = plan_sync._preflight_existing
        injected = {"done": False}

        def preflight_then_edit(pages):
            planned = real_preflight(pages)
            if not injected["done"]:
                injected["done"] = True
                (self.plans / "prd.md").write_text(
                    "# PRD\n\nVersion 2 guardado concurrente.\n", encoding="utf-8"
                )
            return planned

        with redirect_stdout(StringIO()), redirect_stderr(StringIO()), patch.object(
            plan_sync, "_preflight_existing", side_effect=preflight_then_edit
        ):
            ok, result = plan_sync._run_watch_pass(str(self.plans), None, [])
        self.assertFalse(ok)
        self.assertIs(result, plan_sync._RETRY)
        self.assertIn("Version 1.", out.read_text(encoding="utf-8"))
        current = plan_sync._watch_state(self.plans, None, [])
        self.assertNotEqual(result, current)
        with redirect_stdout(StringIO()):
            plan_sync._watch_step(str(self.plans), None, [], current)
        self.assertIn("Version 2 guardado concurrente.", out.read_text(encoding="utf-8"))

        # Ordinary error: correction injected before the error reaches _watch_step.
        self.write("prd.md", "# PRD\n\nEstado con error.\n")
        before = plan_sync._watch_state(self.plans, None, [])

        def error_after_correction(directory_arg, series_names, includes, *, check, capture=False):
            (self.plans / "prd.md").write_text(
                "# PRD\n\nVersion 3 corregida.\n", encoding="utf-8"
            )
            raise plan_html.PlanHtmlError("fallo de prueba")

        with redirect_stderr(StringIO()), patch.object(
            plan_sync, "_reconcile", side_effect=error_after_correction
        ):
            error_state = plan_sync._watch_step(str(self.plans), None, [], before)
        self.assertEqual(before, error_state)
        current = plan_sync._watch_state(self.plans, None, [])
        self.assertNotEqual(error_state, current)

        stable = current
        with redirect_stderr(StringIO()), patch.object(
            plan_sync, "_reconcile", side_effect=plan_html.PlanHtmlError("error estable")
        ):
            stable_state = plan_sync._watch_step(str(self.plans), None, [], stable)
        self.assertEqual(stable, stable_state)
        self.assertEqual(stable_state, plan_sync._watch_state(self.plans, None, []))

        with redirect_stdout(StringIO()):
            plan_sync._watch_step(str(self.plans), None, [], current)
        self.assertIn("Version 3 corregida.", out.read_text(encoding="utf-8"))
        self.assertEqual(0, self.run_pm(self.plans, "--check").returncode)

    def test_watch_overflow_state_stays_bounded_and_recovers(self):
        for index in range(65):
            self.write(f"spec-{index:02d}.md", "# S\n")
        proc, out_path, err_path = self.start_watch(self.plans)
        self.wait_for(
            lambda: "too many recognized" in err_path.read_text(encoding="utf-8"),
            "overflow error",
        )
        self.assertEqual([], list(self.plans.glob("*.html")))
        self.assertIsNone(proc.poll())
        (self.plans / "spec-00.md").unlink()
        self.wait_for(
            lambda: (self.plans / "spec-01.html").is_file()
            and len(list(self.plans.glob("*.html"))) == 64,
            "recovery from overflow",
        )
        self.assertFalse((self.plans / "spec-00.html").exists())
        self.stop_watch(proc, out_path, err_path)

    def test_watch_does_not_follow_replaced_symlink_directory_and_recovers(self):
        self.write("prd.md", "# PRD\n\nOriginal.\n")
        proc, out_path, err_path = self.start_watch(self.plans)
        self.wait_for(lambda: (self.plans / "prd.html").is_file(), "initial prd.html")

        outside = self.work / "outside"
        outside.mkdir()
        (outside / "design.md").write_text("# Spec fuera\n\nTexto.\n", encoding="utf-8")
        backup = self.work / "plans-backup"
        self.plans.rename(backup)
        self.plans.symlink_to(outside)
        self.wait_for(
            lambda: "symlink" in err_path.read_text(encoding="utf-8").lower(),
            "symlink directory rejection",
        )
        time.sleep(0.3)
        self.assertEqual([], list(outside.glob("*.html")))
        self.assertIsNone(proc.poll())

        self.plans.unlink()
        backup.rename(self.plans)
        self.write("prd.md", "# PRD\n\nRecuperado.\n")
        self.wait_for(
            lambda: "Recuperado." in self.read("prd.html"),
            "recovery after symlink directory",
        )
        self.stop_watch(proc, out_path, err_path)

    def test_watch_and_check_are_mutually_exclusive(self):
        p = self.run_pm(self.plans, "--watch", "--check", timeout=10)
        self.assertNotEqual(0, p.returncode)
        self.assertIn("not allowed", (p.stdout + p.stderr).lower())
        self.assertEqual([], list(self.plans.glob("*.html")))


if __name__ == "__main__":
    unittest.main()
