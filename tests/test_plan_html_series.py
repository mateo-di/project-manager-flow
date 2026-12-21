"""Regression tests for the guided three-page HTML series and plain Markdown reading view."""

import html
import io
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from tests.test_plan_html import PM, ROOT, sample_contract


class PlanHtmlGuideTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.work = self.root / "work"
        self.work.mkdir()

    def run_pm(self, *args, cwd=None, timeout=25):
        env = {"HOME": str(self.home), "PATH": os.environ["PATH"]}
        return subprocess.run(
            [str(PM), "html", *[str(a) for a in args]],
            capture_output=True,
            text=True,
            check=False,
            cwd=cwd or self.work,
            env=env,
            timeout=timeout,
        )

    def write(self, relative, content):
        path = self.work / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def read(self, relative):
        return (self.work / relative).read_text(encoding="utf-8")

    def assert_fragment_links_resolve(self, text):
        ids = re.findall(r'id="([^"]+)"', text)
        self.assertEqual(len(ids), len(set(ids)), "duplicate HTML ids")
        for href in re.findall(r'href="#([^"]+)"', text):
            self.assertIn(href, ids, f"broken internal link #{href}")

    def assert_self_contained(self, text):
        lowered = text.lower()
        for needle in (
            "<script", "<link", " src=", 'src="', "<iframe", "<object", "<embed",
            "@import", "javascript:", "http://", "https://",
        ):
            self.assertNotIn(needle, lowered, f"unexpected {needle!r}")
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", lowered), "inline event handler found")
        self.assertIn('<meta name="generator" content="pm-flow html">', text)
        self.assertIn("flex-wrap: wrap", text)
        self.assertIn("white-space: pre-wrap", text)
        self.assertIn("overflow-wrap: anywhere", text)
        self.assertIn("max-width: 100%", text)

    # ── Explicitthree-page series and navigation ─────────────────────────────

    def test_series_common_case_generates_three_independent_linked_pages(self):
        self.write("PRD.md", "# PRD único\n\nContenido exclusivo del PRD.\n")
        self.write(
            "spec-multi-harness.md",
            "# Especificación única\n\nContenido exclusivo de la especificación.\n",
        )
        self.write("workplan.md", "# Plan único\n\nContenido exclusivo del plan de trabajo.\n")
        self.write("specs/foo/spec.md", "# Spec incluida\n\nContenido exclusivo incluido.\n")

        p = self.run_pm(
            "PRD.md",
            "--series", "spec-multi-harness.md", "workplan.md",
            "--include", "specs/foo/spec.md",
        )
        self.assertEqual(0, p.returncode, p.stderr)
        outputs = {
            "prd": self.work / "prd.html",
            "spec": self.work / "spec-multi-harness.html",
            "workplan": self.work / "workplan.html",
        }
        for role, out in outputs.items():
            with self.subTest(role=role):
                self.assertTrue(out.is_file(), f"missing {out.name}")
                self.assertEqual(0o600, stat.S_IMODE(os.stat(out).st_mode))
                text = out.read_text(encoding="utf-8")
                self.assertIn('<html lang="es">', text)
                self.assert_self_contained(text)
                self.assert_fragment_links_resolve(text)
                self.assertIn('class="series-path"', text)
                self.assertEqual(3, len(re.findall(r'class="doc-step(?: |")', text)))
                self.assertEqual(1, text.count('aria-current="page"'))
                self.assertIn("Ruta del plan", text)

        prd = outputs["prd"].read_text(encoding="utf-8")
        spec = outputs["spec"].read_text(encoding="utf-8")
        workplan = outputs["workplan"].read_text(encoding="utf-8")

        self.assertIn("Contenido exclusivo del PRD.", prd)
        self.assertNotIn("Contenido exclusivo de la especificación.", prd)
        self.assertNotIn("Contenido exclusivo incluido.", prd)
        self.assertNotIn("Contenido exclusivo del plan de trabajo.", prd)
        self.assertIn('href="spec-multi-harness.html"', prd)
        self.assertIn('class="pager-link pager-next"', prd)
        self.assertNotIn("pager-prev", prd)

        self.assertIn("Contenido exclusivo de la especificación.", spec)
        self.assertIn("Contenido exclusivo incluido.", spec)
        self.assertIn("Markdown original — spec-multi-harness.md", spec)
        self.assertIn("Markdown original — specs/foo/spec.md", spec)
        self.assertNotIn("Contenido exclusivo del PRD.", spec)
        self.assertNotIn("Contenido exclusivo del plan de trabajo.", spec)
        self.assertIn('href="prd.html"', spec)
        self.assertIn('href="workplan.html"', spec)
        self.assertIn('class="pager-link pager-prev"', spec)
        self.assertIn('class="pager-link pager-next"', spec)

        self.assertIn("Contenido exclusivo del plan de trabajo.", workplan)
        self.assertNotIn("Contenido exclusivo incluido.", workplan)
        self.assertIn('href="spec-multi-harness.html"', workplan)
        self.assertIn('class="pager-link pager-prev"', workplan)
        self.assertNotIn("pager-next", workplan)

        # Single-plan pages never emit dead sibling links.
        self.write("notes.md", "# Notas\n\nSolo notas.\n")
        single = self.run_pm("notes.md")
        self.assertEqual(0, single.returncode, single.stderr)
        single_text = self.read("notes.html")
        self.assertNotIn('class="series-path"', single_text)
        self.assertNotIn('class="pager-link', single_text)
        for sibling in ("prd.html", "spec-multi-harness.html", "workplan.html"):
            self.assertNotIn(f'href="{sibling}"', single_text)
            self.assertNotIn(sibling, single_text)
        self.assert_fragment_links_resolve(single_text)
        self.assert_self_contained(single_text)

    def test_series_named_spec_keeps_stem_and_url_encodes_sibling_links(self):
        spec_name = "spec-guía #1?:v2.md"
        spec_out = "spec-guía #1?:v2.html"
        self.write("PRD.md", "# PRD\n\nTexto del PRD.\n")
        self.write(spec_name, "# Spec\n\nTexto de la spec.\n")
        self.write("tasks.md", "# Tareas\n\nTexto de tareas.\n")

        p = self.run_pm("PRD.md", "--series", spec_name, "tasks.md")
        self.assertEqual(0, p.returncode, p.stderr)
        for name in ("prd.html", spec_out, "workplan.html"):
            self.assertTrue((self.work / name).is_file(), name)
            self.assertEqual(0o600, stat.S_IMODE(os.stat(self.work / name).st_mode))

        encoded = quote(spec_out, safe="")
        self.assertIn("%23", encoded)
        self.assertIn("%3F", encoded)
        self.assertIn("%20", encoded)
        self.assertIn("%3A", encoded)
        self.assertEqual(quote(spec_out), quote(spec_out, safe="/"))
        prd = self.read("prd.html")
        workplan = self.read("workplan.html")
        self.assertIn(f'href="{encoded}"', prd)
        self.assertIn(f'href="{encoded}"', workplan)
        self.assertNotIn(f'href="{spec_out}"', prd)
        self.assertNotIn(f'href="{spec_out}"', workplan)
        self.assertNotIn("pager-prev", prd)
        self.assertNotIn("pager-next", workplan)

    def test_series_accepts_existing_role_aliases_case_insensitively(self):
        self.write("PROPOSAL.md", "# Propuesta\n\nTexto.\n")
        self.write("design.md", "# Diseño\n\nTexto.\n")
        self.write("tasks.md", "# Tareas\n\nTexto.\n")
        p = self.run_pm("PROPOSAL.md", "--series", "design.md", "tasks.md")
        self.assertEqual(0, p.returncode, p.stderr)
        for name in ("prd.html", "spec.html", "workplan.html"):
            self.assertTrue((self.work / name).is_file(), name)
            self.assertEqual(0o600, stat.S_IMODE(os.stat(self.work / name).st_mode))

    def test_series_resolves_bare_siblings_from_primary_directory_any_cwd(self):
        self.write("PRD.md", "# PRD\n\nTexto del PRD.\n")
        self.write("design.md", "# Diseño\n\nTexto de la spec.\n")
        self.write("tasks.md", "# Tareas\n\nTexto del plan.\n")
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        p = self.run_pm(
            str(self.work / "PRD.md"), "--series", "design.md", "tasks.md", cwd=elsewhere
        )
        self.assertEqual(0, p.returncode, p.stderr)
        for name in ("prd.html", "spec.html", "workplan.html"):
            out = self.work / name
            self.assertTrue(out.is_file(), name)
            self.assertEqual(0o600, stat.S_IMODE(os.stat(out).st_mode))

        self.write("sub/proposal.md", "# Propuesta\n\nTexto.\n")
        self.write("sub/design.md", "# Diseño\n\nTexto.\n")
        self.write("sub/tasks.md", "# Tareas\n\nTexto.\n")
        explicit = self.run_pm(
            "sub/proposal.md", "--series", "sub/design.md", "sub/tasks.md"
        )
        self.assertEqual(0, explicit.returncode, explicit.stderr)
        for name in ("prd.html", "spec.html", "workplan.html"):
            self.assertTrue((self.work / "sub" / name).is_file(), name)

        self.write("rel/proposal.md", "# Propuesta\n\nTexto.\n")
        self.write("rel/design.md", "# Diseño\n\nTexto.\n")
        self.write("rel/tasks.md", "# Tareas\n\nTexto.\n")
        relative = self.run_pm("rel/proposal.md", "--series", "design.md", "tasks.md")
        self.assertEqual(0, relative.returncode, relative.stderr)
        for name in ("prd.html", "spec.html", "workplan.html"):
            self.assertTrue((self.work / "rel" / name).is_file(), name)

        absolute = self.run_pm(
            str(self.work / "PRD.md"),
            "--series", str(self.work / "design.md"), str(self.work / "tasks.md"),
            cwd=elsewhere,
        )
        self.assertEqual(0, absolute.returncode, absolute.stderr)

    # ── --check reports every missing/stale page without writing ─────────────

    def test_series_check_reports_all_missing_and_stale_with_full_hint(self):
        self.write("PRD.md", "# PRD\n\nTexto inicial.\n")
        self.write("spec.md", "# Spec\n\nTexto inicial.\n")
        self.write("workplan.md", "# Workplan\n\nTexto inicial.\n")
        self.write("specs/foo/spec.md", "# Incluida\n\nTexto incluido inicial.\n")
        hint = shlex.join([
            "pm", "html", "PRD.md", "--series", "spec.md", "workplan.md",
            "--include", "specs/foo/spec.md",
        ])

        missing = self.run_pm(
            "PRD.md", "--series", "spec.md", "workplan.md",
            "--include", "specs/foo/spec.md", "--check",
        )
        self.assertEqual(1, missing.returncode, missing.stderr)
        combined = missing.stdout + missing.stderr
        self.assertEqual(3, combined.count("Missing:"))
        for name in ("prd.html", "spec.html", "workplan.html"):
            self.assertIn(name, combined)
        self.assertIn(hint, combined)
        self.assertGreaterEqual(combined.count(hint), 3)
        for name in ("prd.html", "spec.html", "workplan.html"):
            self.assertFalse((self.work / name).exists(), name)

        made = self.run_pm(
            "PRD.md", "--series", "spec.md", "workplan.md",
            "--include", "specs/foo/spec.md",
        )
        self.assertEqual(0, made.returncode, made.stderr)
        before = {name: (self.work / name).read_bytes() for name in ("prd.html", "spec.html", "workplan.html")}
        current = self.run_pm(
            "PRD.md", "--series", "spec.md", "workplan.md",
            "--include", "specs/foo/spec.md", "--check",
        )
        self.assertEqual(0, current.returncode, current.stderr)
        self.assertEqual(3, current.stdout.count("Current:"))
        self.assertNotIn("Missing:", current.stdout)
        self.assertNotIn("Stale:", current.stdout)

        self.write("specs/foo/spec.md", "# Incluida\n\nTexto incluido cambiado.\n")
        stale = self.run_pm(
            "PRD.md", "--series", "spec.md", "workplan.md",
            "--include", "specs/foo/spec.md", "--check",
        )
        self.assertEqual(1, stale.returncode, stale.stderr)
        self.assertIn("Stale:", stale.stdout)
        self.assertIn("spec.html", stale.stdout)
        self.assertIn(hint, stale.stdout)
        self.assertEqual(2, stale.stdout.count("Current:"))
        self.assertNotIn("Missing:", stale.stdout)
        for name, data in before.items():
            self.assertEqual(data, (self.work / name).read_bytes())

        self.assertEqual(0, self.run_pm(
            "PRD.md", "--series", "spec.md", "workplan.md",
            "--include", "specs/foo/spec.md",
        ).returncode)
        before = {name: (self.work / name).read_bytes() for name in ("prd.html", "spec.html", "workplan.html")}
        (self.work / "prd.html").unlink()
        self.write("workplan.md", "# Workplan\n\nTexto cambiado.\n")
        mixed = self.run_pm(
            "PRD.md", "--series", "spec.md", "workplan.md",
            "--include", "specs/foo/spec.md", "--check",
        )
        self.assertEqual(1, mixed.returncode, mixed.stderr)
        self.assertIn("Missing:", mixed.stdout)
        self.assertIn("prd.html", mixed.stdout)
        self.assertIn("Stale:", mixed.stdout)
        self.assertIn("workplan.html", mixed.stdout)
        self.assertIn("Current:", mixed.stdout)
        self.assertIn("spec.html", mixed.stdout)
        self.assertIn(hint, mixed.stdout)
        self.assertFalse((self.work / "prd.html").exists())
        self.assertEqual(before["spec.html"], (self.work / "spec.html").read_bytes())
        self.assertEqual(before["workplan.html"], (self.work / "workplan.html").read_bytes())

    def test_check_rejects_source_or_include_saved_during_comparison_standalone(self):
        with patch.object(sys, "path", [str(ROOT), *sys.path]):
            from pmflow import plan_html

        for kind in ("source", "include"):
            with self.subTest(kind=kind):
                folder = self.work / f"standalone-{kind}"
                folder.mkdir()
                source = folder / "plan.md"
                include = folder / "extra.md"
                source.write_text("# Plan\n\nVersión inicial.\n", encoding="utf-8")
                include.write_text("# Extra\n\nIncluida inicial.\n", encoding="utf-8")
                made = self.run_pm(str(source), "--include", "extra.md")
                self.assertEqual(0, made.returncode, made.stderr)
                out = folder / "plan.html"
                before = out.read_bytes()
                real_existing = plan_html._existing_output
                changed = {"done": False}

                def existing_then_save(
                    out_path, source_name, folder=folder, kind=kind,
                    real_existing=real_existing, changed=changed,
                ):
                    data = real_existing(out_path, source_name)
                    if not changed["done"]:
                        changed["done"] = True
                        target = folder / ("plan.md" if kind == "source" else "extra.md")
                        temp = folder / ".editor-save.tmp"
                        temp.write_text(
                            "# Plan\n\nVersión guardada por editor.\n" if kind == "source"
                            else "# Extra\n\nIncluida guardada por editor.\n",
                            encoding="utf-8",
                        )
                        os.replace(temp, target)
                    return data

                output = io.StringIO()
                with redirect_stdout(output), patch.object(
                    plan_html, "_existing_output", side_effect=existing_then_save
                ):
                    code = plan_html.render_command(str(source), ["extra.md"], True)
                self.assertEqual(1, code)
                self.assertNotIn("Current:", output.getvalue())
                self.assertIn("Stale:", output.getvalue())
                self.assertEqual(before, out.read_bytes())

    def test_check_rejects_source_or_include_saved_during_comparison_series(self):
        with patch.object(sys, "path", [str(ROOT), *sys.path]):
            from pmflow import plan_html

        for kind in ("source", "include"):
            with self.subTest(kind=kind):
                folder = self.work / f"series-{kind}"
                folder.mkdir()
                (folder / "PRD.md").write_text("# PRD\n\nTexto inicial.\n", encoding="utf-8")
                (folder / "design.md").write_text("# Spec\n\nTexto inicial.\n", encoding="utf-8")
                (folder / "tasks.md").write_text("# Workplan\n\nTexto inicial.\n", encoding="utf-8")
                (folder / "extra").mkdir()
                (folder / "extra" / "spec.md").write_text(
                    "# Incluida\n\nTexto inicial.\n", encoding="utf-8"
                )
                made = self.run_pm(
                    str(folder / "PRD.md"), "--series", "design.md", "tasks.md",
                    "--include", "extra/spec.md",
                )
                self.assertEqual(0, made.returncode, made.stderr)
                outs = {
                    name: (folder / name).read_bytes()
                    for name in ("prd.html", "spec.html", "workplan.html")
                }
                real_existing = plan_html._existing_output
                real_render = plan_html._bounded_render_page
                calls = {"count": 0}
                renders = {"count": 0}

                def counting_render(*args, real_render=real_render, renders=renders, **kwargs):
                    renders["count"] += 1
                    return real_render(*args, **kwargs)

                def existing_then_save(
                    out_path, source_name, folder=folder, kind=kind,
                    real_existing=real_existing, calls=calls,
                ):
                    data = real_existing(out_path, source_name)
                    calls["count"] += 1
                    if calls["count"] == 3:
                        target = folder / ("design.md" if kind == "source" else "extra/spec.md")
                        temp = folder / ".editor-save.tmp"
                        temp.write_text(
                            "# Spec\n\nGuardada por editor.\n" if kind == "source"
                            else "# Incluida\n\nGuardada por editor.\n",
                            encoding="utf-8",
                        )
                        os.replace(temp, target)
                    return data

                output = io.StringIO()
                with (
                    redirect_stdout(output),
                    patch.object(
                        plan_html, "_existing_output", side_effect=existing_then_save
                    ),
                    patch.object(
                        plan_html, "_bounded_render_page", side_effect=counting_render
                    ),
                ):
                    code = plan_html.render_command(
                        str(folder / "PRD.md"), ["extra/spec.md"], True,
                        series=["design.md", "tasks.md"],
                    )
                self.assertEqual(1, code)
                self.assertEqual(3, renders["count"])
                self.assertNotIn("Current:", output.getvalue())
                self.assertIn("Stale:", output.getvalue())
                for name, data in outs.items():
                    self.assertEqual(data, (folder / name).read_bytes())

    def test_check_revalidates_only_explicit_sources_not_directory(self):
        with patch.object(sys, "path", [str(ROOT), *sys.path]):
            from pmflow import plan_html

        folder = self.work / "explicit-only"
        folder.mkdir()
        (folder / "PRD.md").write_text("# PRD\n\nTexto inicial.\n", encoding="utf-8")
        (folder / "design.md").write_text("# Spec\n\nTexto inicial.\n", encoding="utf-8")
        (folder / "tasks.md").write_text("# Workplan\n\nTexto inicial.\n", encoding="utf-8")
        made = self.run_pm(str(folder / "PRD.md"), "--series", "design.md", "tasks.md")
        self.assertEqual(0, made.returncode, made.stderr)
        real_existing = plan_html._existing_output
        calls = {"count": 0}

        def existing_then_add_unrelated(out_path, source_name):
            data = real_existing(out_path, source_name)
            calls["count"] += 1
            if calls["count"] == 1:
                (folder / "spec-extra.md").write_text(
                    "# Extra\n\nNo explícita.\n", encoding="utf-8"
                )
            return data

        output = io.StringIO()
        with redirect_stdout(output), patch.object(
            plan_html, "_existing_output", side_effect=existing_then_add_unrelated
        ):
            code = plan_html.render_command(
                str(folder / "PRD.md"), [], True, series=["design.md", "tasks.md"]
            )
        self.assertEqual(0, code)
        self.assertEqual(3, output.getvalue().count("Current:"))

    # ── Series validation, safety and preflight ──────────────────────────────

    def test_series_rejects_roles_paths_duplicates_symlinks_and_preflights(self):
        self.write("PRD.md", "# PRD\n\nTexto.\n")
        self.write("spec.md", "# Spec\n\nTexto.\n")
        self.write("workplan.md", "# Workplan\n\nTexto.\n")
        self.write("design.md", "# Diseño\n\nTexto.\n")
        self.write("notes.md", "# Notas\n\nTexto.\n")
        self.write("outside/spec.md", "# Fuera\n\nTexto.\n")
        self.write("sub/spec.md", "# Sub\n\nTexto.\n")
        (self.work / "spec-link.md").symlink_to(self.work / "spec.md")

        bad_cases = [
            ("primary-role", ("design.md", "--series", "spec.md", "workplan.md"), ("PRD", "prd.md")),
            ("spec-role", ("PRD.md", "--series", "notes.md", "workplan.md"), ("SPEC", "design.md")),
            ("workplan-role", ("PRD.md", "--series", "spec.md", "notes.md"), ("WORKPLAN", "workplan.md")),
            ("same-directory", ("PRD.md", "--series", "sub/spec.md", "workplan.md"), ("same directory",)),
            ("traversal", ("PRD.md", "--series", "../outside/spec.md", "workplan.md"), ("traversal", "..")),
            ("absolute-unrelated", ("PRD.md", "--series", str(self.root / "x" / "spec.md"), "workplan.md"), ("same directory", "not found")),
            ("symlink", ("PRD.md", "--series", "spec-link.md", "workplan.md"), ("symlink",)),
            ("duplicate-role-file", ("PRD.md", "--series", "spec.md", "spec.md"), ("WORKPLAN", "tasks.md")),
        ]
        for name, args, words in bad_cases:
            with self.subTest(case=name):
                p = self.run_pm(*args)
                self.assertNotEqual(0, p.returncode, p.stdout)
                message = p.stderr.lower()
                self.assertTrue(any(word.lower() in message for word in words), p.stderr)
                self.assertNotIn("Traceback", p.stderr)
                for out in ("prd.html", "spec.html", "workplan.html"):
                    self.assertFalse((self.work / out).exists(), out)

        include_dup = self.run_pm(
            "PRD.md", "--series", "spec.md", "workplan.md", "--include", "spec.md"
        )
        self.assertNotEqual(0, include_dup.returncode)
        self.assertIn("duplicate", include_dup.stderr.lower())
        self.assertFalse((self.work / "prd.html").exists())

        os.link(self.work / "spec.md", self.work / "tasks.md")
        hardlink = self.run_pm("PRD.md", "--series", "spec.md", "tasks.md")
        self.assertNotEqual(0, hardlink.returncode)
        self.assertIn("duplicate", hardlink.stderr.lower())
        self.assertFalse((self.work / "prd.html").exists())
        (self.work / "tasks.md").unlink()

        # Invalid contract in the last role preflights all pages: nothing is written.
        self.write(
            "workplan.md",
            "# Workplan\n\n```pm-flow\n{not valid json}\n```\n",
        )
        failed_render = self.run_pm("PRD.md", "--series", "spec.md", "workplan.md")
        self.assertNotEqual(0, failed_render.returncode)
        for out in ("prd.html", "spec.html", "workplan.html"):
            self.assertFalse((self.work / out).exists(), out)
        self.write("workplan.md", "# Workplan\n\nTexto.\n")

        # An unrelated existing output for one role blocks every write.
        self.write("workplan.html", "<html>ajeno</html>\n")
        blocked = self.run_pm("PRD.md", "--series", "spec.md", "workplan.md")
        self.assertNotEqual(0, blocked.returncode)
        self.assertIn("unrelated HTML", blocked.stderr)
        self.assertEqual("<html>ajeno</html>\n", self.read("workplan.html"))
        for out in ("prd.html", "spec.html"):
            self.assertFalse((self.work / out).exists(), out)

    # ── Flow conditions, branches, sidebar and focus ─────────────────────────

    def test_flow_conditions_navigation_sidebar_and_focus(self):
        contract = sample_contract()
        contract["pasos"][0]["aristas"][0]["etiqueta"] = "si el formulario está completo, seguir"
        contract["pasos"][0]["aristas"][1]["etiqueta"] = "si falta un dato, revisar la excepción"
        self.write(
            "design.md",
            "# Diseño\n\n```pm-flow\n" + json.dumps(contract, ensure_ascii=False, indent=2) + "\n```\n",
        )
        p = self.run_pm("design.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = self.read("spec.html")
        self.assert_self_contained(text)
        self.assert_fragment_links_resolve(text)

        match = re.search(
            r'<article class="diagram-source" id="diagrama-paso-P1">(.*?)</article>',
            text,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        diagram = match.group(1)
        self.assertIn("si el formulario está completo, seguir", diagram)
        self.assertIn("si falta un dato, revisar la excepción", diagram)
        self.assertIn('<span class="edge-label">normal</span>', diagram)
        self.assertIn('<span class="edge-label">excepción</span>', diagram)
        self.assertIn('href="#paso-P2"', diagram)
        self.assertIn('href="#paso-P3"', diagram)
        self.assertIn("class=\"edge-condition\"", diagram)
        self.assertIn('class="diagram-branch"', diagram)
        self.assertIn('class="branch-end"', diagram)
        self.assertIn("Ir al paso", diagram)
        for anchor in re.findall(
            r'<a class="diagram-edge edge-[^"]+"[^>]*>(.*?)</a>', diagram, re.DOTALL
        ):
            self.assertIn('class="branch-end"', anchor)
            self.assertIn('<svg class="edge-arrow"', anchor)
            self.assertIn('class="diagram-target"', anchor)
        self.assertIn("border-left: 2px solid var(--connector)", text)
        self.assertIn(".diagram-branch::after", text)
        self.assertIn(".diagram-edges::before", text)
        self.assertIn("@media (max-width: 720px)", text)
        self.assertIn(".diagram-node::after", text)

        p1 = re.search(r'<article class="step" id="paso-P1">.*?</article>', text, re.DOTALL).group(0)
        self.assertIn("si el formulario está completo, seguir", p1)
        self.assertIn('href="#diagrama-paso-P1"', p1)
        self.assertIn('href="#mapa"', p1)
        self.assertIn("Volver al mapa", p1)

        self.assertIn('id="indice"', text)
        self.assertIn('class="toc-nav"', text)
        self.assertIn("En esta página", text)
        self.assertIn('href="#lectura"', text)
        self.assertIn('href="#resumen"', text)
        self.assertIn('href="#flujo"', text)
        self.assertIn('href="#trazabilidad"', text)
        self.assertIn("position: sticky", text)
        self.assertIn("focus-visible", text)
        self.assertIn(":target", text)
        self.assertIn("min-height: 2.75rem", text)
        self.assertIn("@media print", text)
        self.assertIn("@media (max-width: 640px)", text)
        self.assertNotIn('class="series-path"', text)
        self.assertNotIn('class="pager-link', text)
        for sibling in ("prd.html", "spec.html", "workplan.html"):
            self.assertNotIn(f'href="{sibling}"', text)

    # ── Plain Markdown reading content, outline, excerpts and inertness ──────

    def test_plain_markdown_has_readable_sections_outline_and_is_inert(self):
        long_marker = "MARCADOR-FINAL-DEL-PÁRRAFO"
        md = (
            "---\n"
            "title: Metadato oculto\n"
            "tags: [uno, dos]\n"
            "---\n"
            "# Plan de lectura\n\n"
            "Introducción con **énfasis**, `código` y [un enlace](javascript:alert('x')).\n\n"
            "## Contexto real\n\n"
            + ("Párrafo extenso de contexto para la persona lectora. " * 8)
            + long_marker + "\n\n"
            "- primer punto\n"
            "- segundo punto\n\n"
            "### Ejemplo interno\n\n"
            "```md\n# Título falso dentro de ejemplo\n```\n\n"
            "## Ejemplo\n\n"
            "Este ejemplo no debe aparecer en la navegación.\n\n"
            "## Datos\n\n"
            "| Columna | Otra |\n"
            "| --- | --- |\n"
            "| A | B |\n\n"
            "> Cita breve de contexto.\n\n"
            "```python\nprint(\"hola <mundo>\")\n```\n\n"
            "## Metadata\n\n"
            "Tampoco va en la navegación.\n\n"
            "## Cierre\n\n"
            "<script>alert('no')</script> y <img src=\"x\">.\n"
        )
        self.write("plan.md", md)
        p = self.run_pm("plan.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = self.read("plan.html")
        self.assertIn('<meta name="generator" content="pm-flow html">', text)
        self.assertIn("flex-wrap: wrap", text)
        self.assertIn("max-width: 100%", text)
        self.assert_fragment_links_resolve(text)
        self.assertNoRawHtml(text)
        self.assertNotIn("<svg", text)

        reading_start = text.index('id="lectura"')
        reading_end = text.index('id="fuentes"')
        reading = text[reading_start:reading_end]
        self.assertIn("Lectura guiada", reading)
        self.assertIn("Contexto real", reading)
        self.assertIn("<strong>énfasis</strong>", reading)
        self.assertIn("<code>código</code>", reading)
        self.assertIn("<li>primer punto</li>", reading)
        self.assertIn("<table>", reading)
        self.assertIn('<th scope="col">Columna</th>', reading)
        self.assertIn("<blockquote><p>Cita breve de contexto.</p></blockquote>", reading)
        self.assertIn("hola &lt;mundo&gt;", reading)
        self.assertIn(long_marker, reading)
        self.assertIn("&lt;script&gt;alert(&#x27;no&#x27;)&lt;/script&gt;", reading)
        self.assertIn("&lt;img src=&quot;x&quot;&gt;", reading)
        self.assertNotIn("href=\"javascript", reading.lower())
        self.assertNotIn("title: Metadato oculto", reading)

        outline = re.search(
            r'<nav class="md-outline" id="lectura-indice"[^>]*>(.*?)</nav>', text, re.DOTALL
        ).group(1)
        self.assertIn("Contexto real", outline)
        self.assertIn("Datos", outline)
        self.assertIn("Cierre", outline)
        for hidden in (
            "Metadato oculto", "Título falso dentro", ">Ejemplo<", "Metadata"
        ):
            self.assertNotIn(hidden, outline)
        hrefs = re.findall(r'href="#(lectura-[^"]+)"', outline)
        self.assertGreaterEqual(len(hrefs), 3)
        ids = set(re.findall(r'id="([^"]+)"', text))
        for href in hrefs:
            self.assertIn(href, ids)
        excerpts = re.findall(r'<span class="outline-excerpt">“(.*?)”</span>', outline, re.DOTALL)
        self.assertTrue(excerpts)
        for excerpt in excerpts:
            self.assertLessEqual(len(html.unescape(excerpt)), 150)
        self.assertIn("…", "".join(excerpts))

        # Compact missing metadata lives in the first stage, not as empty sections.
        summary = re.search(r'<section id="resumen".*?</section>', text, re.DOTALL).group(0)
        for phrase in (
            "sin resumen declarado",
            "sin decisiones pendientes declaradas",
            "No declarada por el autor",
            "Sin flujo declarado",
            "sin trazabilidad declarada",
        ):
            self.assertIn(phrase, summary)
        self.assertNotIn('id="alcance"', text)
        self.assertNotIn('id="flujo"', text)
        self.assertNotIn('id="trazabilidad"', text)
        self.assertIn("Contrato pm-flow: ausente", text)
        self.assertIn(html.escape(md), text)
        self.assertIn('id="lectura"', text)
        self.assertIn('<details class="source" id="fuente-1">', text)
        self.assertNotIn('<details class="source" open', text)
        self.assertIn("summary::before", text)
        self.assertIn("details[open] > summary::before", text)
        self.assertIn("prefers-reduced-motion: reduce", text)
        self.assertIn("scroll-behavior: auto", text)
        self.assertIn('<details class="mobile-toc">', text)
        self.assertIn('grid-template-areas: "main"', text)

    def test_content_first_summary_excerpt_diagnostics_and_compact_guide(self):
        md = (
            "---\n"
            "title: Ficha oculta\n"
            "---\n"
            "# Plan de reservas\n\n"
            "Introducción general que no es el extracto preferido.\n\n"
            "## 1. Resultado esperado\n\n"
            "La reserva queda confirmada y visible para la persona solicitante.\n\n"
            "## Detalle\n\n"
            "Texto adicional del plan.\n"
        )
        self.write("PRD.md", md)
        p = self.run_pm("PRD.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = self.read("prd.html")
        header = re.search(r'<header class="page-header">(.*?)</header>', text, re.DOTALL).group(0)
        self.assertIn('<p class="eyebrow">PRD · Por qué y qué</p>', header)
        self.assertNotIn("página estática", header.lower())
        self.assertIn("<h1>Plan de reservas</h1>", header)

        summary = re.search(r'<section id="resumen".*?</section>', text, re.DOTALL).group(0)
        self.assertIn("Extracto del documento", summary)
        self.assertIn("La reserva queda confirmada y visible", summary)
        self.assertNotIn("Introducción general que no es el extracto", summary)
        self.assertNotIn("Ficha oculta", summary)
        self.assertNotIn('class="quick-view"', summary)
        self.assertNotIn('class="quick-card"', summary)
        self.assertIn('class="quick-guide"', summary)
        self.assertEqual(1, summary.count('<details class="diagnostics">'))
        diagnostics = re.search(
            r'<details class="diagnostics">.*?</details>', summary, re.DOTALL
        ).group(0)
        for phrase in (
            "sin resumen declarado",
            "sin decisiones pendientes declaradas",
            "sin alcance declarado",
            "sin límites declarados",
            "Sin flujo declarado",
            "sin trazabilidad declarada",
        ):
            self.assertIn(phrase, diagnostics)
        self.assertNotIn("sin resumen declarado", summary.replace(diagnostics, "", 1))
        self.assertIn('class="approval"', summary)
        self.assertNotIn('class="approval"', diagnostics)
        self.assertLess(
            summary.index("La reserva queda confirmada y visible"),
            summary.index("Pregunta guía"),
        )
        self.assertLess(
            summary.index("</details>"),
            summary.index('class="approval"'),
        )
        self.assertEqual(3, summary.count('class="pending"'))

        notes = self.write("notes.md", "# Notas\n\nPrimer párrafo real del documento.\n")
        self.assertTrue(notes.is_file())
        p = self.run_pm("notes.md")
        self.assertEqual(0, p.returncode, p.stderr)
        notes_summary = re.search(
            r'<section id="resumen".*?</section>', self.read("notes.html"), re.DOTALL
        ).group(0)
        self.assertIn("Primer párrafo real del documento.", notes_summary)
        excerpt_match = re.search(
            r'<p class="lead-text">(.*?)</p>', notes_summary, re.DOTALL
        )
        self.assertIsNotNone(excerpt_match)
        self.assertLessEqual(len(html.unescape(excerpt_match.group(1))), 320)

        contract = sample_contract()
        self.write("spec.md", "# Spec\n\n```pm-flow\n"
                   + json.dumps(contract, ensure_ascii=False, indent=2) + "\n```\n")
        p = self.run_pm("spec.md")
        self.assertEqual(0, p.returncode, p.stderr)
        contract_text = self.read("spec.html")
        summary = re.search(r'<section id="resumen".*?</section>', contract_text, re.DOTALL).group(0)
        self.assertIn(html.escape(contract["resumen"]), summary)
        self.assertLess(
            summary.index(html.escape(contract["resumen"])),
            summary.index("Pregunta guía"),
        )
        self.assertIn('<details class="diagnostics">', summary)
        self.assertIn("Contrato pm-flow: presente", summary)
        self.assertIn("Versión: 0.3", summary)

    def test_plain_text_protects_code_before_links_and_underscore_emphasis(self):
        with patch.object(sys, "path", [str(ROOT), *sys.path]):
            from pmflow import plan_markdown

        lead = plan_markdown.extract_lead(
            "# Plan\n\nIntro\n\n## _Resumen_\n\nUsar `handlers[key](arg)`.\n"
        )
        self.assertEqual("Usar handlers[key](arg).", lead)
        self.assertEqual(
            "Usar handlers[key](arg) y retry_count.",
            plan_markdown._plain_text("Usar `handlers[key](arg)` y retry_count."),
        )
        self.assertEqual("Resumen", plan_markdown._plain_text("_Resumen_"))
        self.assertEqual("Examples", plan_markdown._plain_text("_Examples_"))
        self.assertEqual("retry_count", plan_markdown._plain_text("retry_count"))
        self.assertEqual("foo_bar_baz", plan_markdown._plain_text("foo_bar_baz"))
        self.assertEqual("_Resumen_", plan_markdown._plain_text("`_Resumen_`"))
        self.assertEqual(
            "enlace y a[b](c)",
            plan_markdown._plain_text("[enlace](https://ejemplo.test) y `a[b](c)`"),
        )
        self.assertEqual(
            "_private and public_",
            plan_markdown._plain_text("[_private](a) and [public_](b)"),
        )
        self.assertEqual(
            "Build",
            plan_markdown._plain_text("[![Build](badge.svg)](https://example.test)"),
        )
        self.assertEqual(
            "Resumen",
            plan_markdown._plain_text("[_Resumen_](https://ejemplo.test)"),
        )
        self.assertEqual(
            "Texto real.",
            plan_markdown.extract_lead(
                "# Plan\n\n## _Examples_\n\nNo debe ser extracto.\n\n## Contexto\n\nTexto real.\n"
            ),
        )
        reading = plan_markdown.render_markdown_reading(
            "# Plan\n\n## _Examples_\n\nNo va.\n\n## Contexto\n\nSí va.\n"
        )
        self.assertNotIn("_Examples_", reading["outline"])
        self.assertIn("Contexto", reading["outline"])

    def test_markdown_table_mobile_stack_and_work_bounds(self):
        wide_row = "| " + " | ".join(["x"] * 600) + " |"
        md = (
            "# Plan con tabla\n\n"
            "| R | Estado |\n| --- | --- |\n| R1 | Ver **caso** `ok` |\n"
            + wide_row + "\n\n"
            "Texto final del plan.\n"
        )
        self.write("plan.md", md)
        p = self.run_pm("plan.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = self.read("plan.html")
        reading = text[text.index('id="lectura"'):text.index('id="fuentes"')]
        self.assertIn('<td data-label="R"><span>R1</span></td>', reading)
        self.assertIn('<td data-label="Estado"><span>Ver <strong>caso</strong> <code>ok</code></span></td>', reading)
        self.assertEqual(2, reading.count("<td"))
        self.assertIn("Tabla recortada en la vista legible", reading)
        self.assertLess(len(reading), 20000)
        self.assertIn("attr(data-label)", text)
        self.assertIn("grid-template-columns: minmax(4.5rem, 34%) minmax(0, 1fr)", text)
        self.assertIn("overflow-x: visible", text)
        self.assertIn("white-space: nowrap", text)
        self.assertIn(html.escape(md), text)
        self.assert_self_contained(text)

        long_para = "inicio " + ("**negrita** y `código` " * 400) + "fin"
        self.write("long.md", "# Largo\n\n" + long_para + "\n")
        p = self.run_pm("long.md")
        self.assertEqual(0, p.returncode, p.stderr)
        long_text = self.read("long.html")
        long_reading = long_text[long_text.index('id="lectura"'):long_text.index('id="fuentes"')]
        self.assertIn("**negrita**", long_reading)
        self.assertIn("`código`", long_reading)
        self.assertNotIn("<strong>negrita</strong>", long_reading)
        self.assertNotIn("<code>código</code>", long_reading)
        self.assertIn(html.escape(long_para), long_text)

        huge = "# Enorme\n\n" + ("palabra " * 50000) + "\n"
        self.write("huge.md", huge)
        p = self.run_pm("huge.md")
        self.assertEqual(0, p.returncode, p.stderr)
        huge_text = self.read("huge.html")
        reading = huge_text[huge_text.index('id="lectura"'):huge_text.index('id="fuentes"')]
        self.assertIn("Documento extenso o demasiado complejo", reading)
        self.assertIn("Fuentes", reading)
        self.assertIn(html.escape(huge), huge_text)
        self.assertLess(len(huge_text), 1_000_000)
        self.assertEqual(0o600, stat.S_IMODE(os.stat(self.work / "huge.html").st_mode))
        self.assert_fragment_links_resolve(huge_text)

    def assertNoRawHtml(self, text):
        self.assertNotIn("<script>", text.lower())
        self.assertNotIn("<img", text.lower())
        self.assertNotIn("<iframe", text.lower())
        for href in re.findall(r'href="([^"]+)"', text):
            self.assertTrue(href.startswith("#"), f"unexpected non-local href {href!r}")


if __name__ == "__main__":
    unittest.main()
