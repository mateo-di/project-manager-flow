"""CLI tests for `pm html`: self-contained Spanish HTML from explicit Markdown plans."""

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

ROOT = Path(__file__).resolve().parent.parent
PM = ROOT / "bin" / "pm"
TEMPLATE = ROOT / "templates" / "pm-flow-example.md"
EDGE_TYPES = {"normal", "exception", "block", "wait", "parallel", "recovery"}
EDGE_LABELS = {
    "normal": "normal",
    "exception": "excepción",
    "block": "bloqueo",
    "wait": "espera",
    "parallel": "paralelo",
    "recovery": "recuperación",
}


def sample_contract():
    """A distinct fictional contract: a community tool-lending plan."""
    return {
        "version": "0.3",
        "titulo": "Préstamo de herramientas — plan ficticio",
        "resumen": "Resumen escrito por el autor: registrar préstamos ficticios de herramientas comunitarias.",
        "decisiones_pendientes": [
            "Confirmar si se permite un segundo préstamo.",
            "Definir el horario de devolución ficticio.",
        ],
        "alcance": "Solo el préstamo de herramientas del taller vecinal de ejemplo.",
        "limites": ["Sin pagos en línea.", "Sin integración con otros sistemas."],
        "aprobacion": {"estado": "pendiente", "detalle": "Pendiente de revisión de la coordinadora."},
        "pasos": [
            {
                "id": "P1",
                "titulo": "Recibir solicitud",
                "actor": "Persona socia",
                "datos": ["Formulario de préstamo", "Identificador de la herramienta"],
                "conclusion": "La solicitud queda registrada.",
                "ejemplo": "Una persona pide un taladro para el sábado.",
                "estado": "verificado",
                "aristas": [
                    {"destino": "P2", "tipo": "normal"},
                    {"destino": "P3", "tipo": "exception"},
                ],
            },
            {
                "id": "P2",
                "titulo": "Verificar disponibilidad",
                "actor": "Encargada del taller",
                "datos": ["Inventario ficticio", "Calendario de reservas"],
                "conclusion": "La herramienta está libre o no lo está.",
                "ejemplo": "El taladro está reservado el sábado por la mañana.",
                "estado": "propuesto",
                "aristas": [
                    {"destino": "P4", "tipo": "parallel"},
                    {"destino": "P5", "tipo": "wait"},
                ],
            },
            {
                "id": "P3",
                "titulo": "Revisar excepción de socio",
                "actor": "Coordinadora",
                "datos": ["Ficha de la persona socia"],
                "conclusion": "Se autoriza o se rechaza la excepción.",
                "ejemplo": "Una persona nueva pide un préstamo por única vez.",
                "estado": "verificado",
                "aristas": [{"destino": "P4", "tipo": "block"}],
            },
            {
                "id": "P4",
                "titulo": "Confirmar reserva",
                "actor": "Encargada del taller",
                "datos": ["Reserva confirmada", "Comprobante ficticio"],
                "conclusion": "La reserva queda confirmada.",
                "ejemplo": "Se confirma el taladro para el sábado a las diez.",
                "estado": "verificado",
                "aristas": [],
            },
            {
                "id": "P5",
                "titulo": "Esperar devolución",
                "actor": "Persona socia",
                "datos": ["Fecha de devolución", "Estado de la herramienta"],
                "conclusion": "La herramienta vuelve al inventario.",
                "ejemplo": "El taladro se devuelve el lunes siguiente.",
                "estado": "propuesto",
                "aristas": [{"destino": "P4", "tipo": "recovery"}],
            },
        ],
        "trazabilidad": {
            "requisitos": [
                {
                    "id": "R1",
                    "texto": "Registrar cada solicitud ficticia.",
                    "escenarios": ["S1"],
                    "tareas": ["T1"],
                    "pruebas": ["X1"],
                    "estado": "verificado",
                },
                {
                    "id": "R2",
                    "texto": "Avisar cuando falta una herramienta.",
                    "escenarios": ["S2"],
                    "estado": "propuesto",
                },
                {"id": "R3", "texto": "Requisito sin trazabilidad.", "pruebas": ["X99"]},
            ],
            "escenarios": [
                {
                    "id": "S1",
                    "texto": "Solicitud completa.",
                    "requisitos": ["R1"],
                    "tareas": ["T1"],
                    "pruebas": ["X1"],
                    "estado": "verificado",
                },
                {
                    "id": "S2",
                    "texto": "Solicitud sin herramienta.",
                    "requisitos": ["R2"],
                    "estado": "propuesto",
                },
            ],
            "tareas": [
                {"id": "T1", "texto": "Modelar el préstamo.", "requisitos": ["R1"], "pruebas": ["X1"],
                 "estado": "propuesto"},
                {"id": "T2", "texto": "Tarea sin pruebas declaradas.", "requisitos": ["R2"],
                 "estado": "propuesto"},
            ],
            "pruebas": [
                {"id": "X1", "texto": "Prueba ficticia de registro.", "escenarios": ["S1"],
                 "estado": "propuesto"}
            ],
        },
    }


def pm_flow_markdown(contract=None, before="# Plan ficticio\n\n", after="\n\nTexto del plan.\n"):
    block = json.dumps(contract if contract is not None else sample_contract(), ensure_ascii=False, indent=2)
    return f"{before}```pm-flow\n{block}\n```{after}"


class PlanHtmlTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.work = self.root / "work"
        self.work.mkdir()

    def run_pm(self, *args, cwd=None, timeout=20):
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

    def write(self, relative, content, mode="text"):
        path = self.work / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if mode == "bytes":
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def assert_no_script_or_network(self, text):
        low = text.lower()
        for needle in (
            "<script", "<link", " src=", "src=\"", "<iframe", "<object", "<embed",
            "@import", "javascript:", "http://", "https://",
        ):
            self.assertNotIn(needle, low, f"unexpected {needle!r}")
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", low), "inline event handler found")
        self.assertIn('<meta name="generator" content="pm-flow html">', text)

    def assert_safe_css(self, text):
        self.assertIn("white-space: pre-wrap", text)
        self.assertIn("overflow-wrap: anywhere", text)
        self.assertIn("max-width: 100%", text)
        self.assertIn("flex-wrap: wrap", text)
        self.assertIn('name="viewport"', text)
        self.assertIn("width=device-width", text)

    def trace_article(self, text, slug, trace_id):
        match = re.search(
            rf'<article class="trace-item" id="traza-{slug}-{re.escape(trace_id)}">(.*?)</article>',
            text,
            re.DOTALL,
        )
        self.assertIsNotNone(match, f"missing trace item {slug}-{trace_id}")
        return match.group(1)

    def diagram_source(self, text, step_id):
        match = re.search(
            rf'<article class="diagram-source" id="diagrama-paso-{re.escape(step_id)}">(.*?)</article>',
            text,
            re.DOTALL,
        )
        self.assertIsNotNone(match, f"missing diagram source {step_id}")
        return match.group(1)

    # ── CLI surface and output naming ─────────────────────────────────────────

    def test_help_lists_source_include_and_check(self):
        p = self.run_pm("--help")
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertIn("SOURCE.md", p.stdout)
        self.assertIn("--include", p.stdout)
        self.assertIn("--check", p.stdout)

    def test_output_names_for_all_formats(self):
        cases = [
            ("prd.md", "prd.html"),
            ("proposal.md", "prd.html"),
            ("design.md", "spec.html"),
            ("spec.md", "spec.html"),
            ("spec-dev.md", "spec.html"),
            ("tasks.md", "workplan.html"),
            ("workplan.md", "workplan.html"),
            ("notes.md", "notes.html"),
            ("plan.md", "plan.html"),
        ]
        for index, (source, expected) in enumerate(cases):
            with self.subTest(source=source):
                folder = self.work / f"case{index}"
                folder.mkdir()
                (folder / source).write_text(f"# {source}\n\nContenido {index}.\n", encoding="utf-8")
                p = self.run_pm(source, cwd=folder)
                self.assertEqual(0, p.returncode, p.stderr)
                out = folder / expected
                self.assertTrue(out.is_file(), p.stdout + p.stderr)
                self.assertEqual(0o600, stat.S_IMODE(os.stat(out).st_mode))
                self.assertEqual([], [f.name for f in folder.iterdir() if f.name.startswith(".pm-html-")])

    # ── Plain Markdown, self-containment and explicit missing data ───────────

    def test_plain_markdown_still_works_with_explicit_gaps(self):
        md = "# Solo Markdown\n\nNotas libres <sin contrato> & \"comillas\".\n"
        prd = self.write("prd.md", md)
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        out = self.work / "prd.html"
        self.assertTrue(out.is_file())
        text = out.read_text(encoding="utf-8")

        self.assertIn('<html lang="es">', text)
        self.assertEqual(0o600, stat.S_IMODE(os.stat(out).st_mode))
        self.assert_no_script_or_network(text)
        self.assert_safe_css(text)

        self.assertIn("Contrato pm-flow: ausente", text)
        self.assertIn("sin resumen declarado", text)
        self.assertIn("sin decisiones pendientes declaradas", text)
        self.assertIn("Sin flujo declarado", text)
        self.assertIn("sin trazabilidad declarada", text)
        self.assertIn("No declarada por el autor", text)
        self.assertIn(html.escape(md), text)
        self.assertNotIn("<svg", text)
        self.assertNotIn("aprobado", text.lower())

        self.assertEqual(["prd.html", "prd.md"], sorted(f.name for f in self.work.iterdir()))
        self.assertFalse((self.home / ".local").exists())
        self.assertEqual(md, prd.read_text(encoding="utf-8"))

    def test_exact_escaped_markdown_crlf_and_identified_files(self):
        md = pm_flow_markdown(sample_contract()).replace("\n", "\r\n")
        md += "\r\nTexto con <script>alert('x')</script> & ñandú.\r\n"
        include_text = "## Especificación\r\n\r\nDetalle <b>literal</b> & más «comillas».\r\n"
        self.write("prd.md", md.encode("utf-8"), mode="bytes")
        self.write("specs/auth/spec.md", include_text.encode("utf-8"), mode="bytes")

        p = self.run_pm("prd.md", "--include", "specs/auth/spec.md")
        self.assertEqual(0, p.returncode, p.stderr)
        raw = (self.work / "prd.html").read_bytes()
        text = raw.decode("utf-8")

        self.assertIn("\r\n", text, "CRLF inside the escaped Markdown was normalized")
        self.assertIn(html.escape(md), text)
        self.assertIn(html.escape(include_text), text)
        self.assertIn("Markdown original — prd.md", text)
        self.assertIn("Markdown original — specs/auth/spec.md", text)
        self.assertIn("<details", text)
        self.assertNotIn("<script>alert", text)
        self.assert_no_script_or_network(text)

    # ── Contract content, diagram, trace, approval ────────────────────────────

    def test_contract_renders_author_spanish_content_and_metadata(self):
        contract = sample_contract()
        self.write("prd.md", pm_flow_markdown(contract))
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "prd.html").read_text(encoding="utf-8")

        self.assertIn("Contrato pm-flow: presente", text)
        self.assertIn(html.escape(contract["titulo"]), text)
        self.assertIn(html.escape(contract["resumen"]), text)
        for decision in contract["decisiones_pendientes"]:
            self.assertIn(html.escape(decision), text)
        self.assertIn(html.escape(contract["alcance"]), text)
        for limite in contract["limites"]:
            self.assertIn(html.escape(limite), text)
        self.assertIn(contract["version"], text)
        self.assertIn("Aprobación", text)
        self.assertIn("Pendiente", text)
        self.assertIn(html.escape(contract["aprobacion"]["detalle"]), text)

        for step in contract["pasos"]:
            self.assertIn(f'id="paso-{step["id"]}"', text)
            for field in ("titulo", "actor", "conclusion", "ejemplo"):
                self.assertIn(html.escape(step[field]), text)
            for dato in step["datos"]:
                self.assertIn(html.escape(dato), text)

        self.assertIn("<details", text)
        self.assertIn("Ejemplo", text)
        self.assertIn("Verificado", text)
        self.assertIn("Propuesto", text)
        self.assert_no_script_or_network(text)
        self.assert_safe_css(text)

    def test_summary_and_approval_precede_map(self):
        contract = sample_contract()
        self.write("prd.md", pm_flow_markdown(contract))
        self.assertEqual(0, self.run_pm("prd.md").returncode)
        text = (self.work / "prd.html").read_text(encoding="utf-8")
        summary_at = text.index(html.escape(contract["resumen"]))
        decision_at = text.index(html.escape(contract["decisiones_pendientes"][0]))
        approval_at = text.index(html.escape(contract["aprobacion"]["detalle"]))
        map_at = text.index('id="mapa"')
        self.assertLess(summary_at, decision_at)
        self.assertLess(decision_at, approval_at)
        self.assertLess(approval_at, map_at)

        self.write("notes.md", "# Notas\n\nSolo texto.\n")
        self.assertEqual(0, self.run_pm("notes.md").returncode)
        plain = (self.work / "notes.html").read_text(encoding="utf-8")
        self.assertLess(plain.index("sin resumen declarado"), plain.index("No declarada por el autor"))
        self.assertLess(plain.index("No declarada por el autor"), plain.index('id="mapa"'))

    def test_graph_diagram_links_edges_map_and_back(self):
        self.write("prd.md", pm_flow_markdown())
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "prd.html").read_text(encoding="utf-8")

        self.assertIn('id="diagrama"', text)
        self.assertIn('class="flow-diagram"', text)
        self.assertIn('class="edge-arrow"', text)

        expected_edges = {
            "P1": [("P2", "normal"), ("P3", "exception")],
            "P2": [("P4", "parallel"), ("P5", "wait")],
            "P3": [("P4", "block")],
            "P4": [],
            "P5": [("P4", "recovery")],
        }
        for source, edges in expected_edges.items():
            with self.subTest(source=source):
                block = self.diagram_source(text, source)
                self.assertIn(f'href="#paso-{source}"', block)
                found = re.findall(
                    r'<a class="diagram-edge edge-([^"]+)" href="#paso-([^"]+)" data-tipo="([^"]+)">'
                    r'(.*?)</a>',
                    block,
                    re.DOTALL,
                )
                self.assertEqual(edges, [(target, kind) for _, target, kind, _ in found])
                for class_kind, target, data_kind, content in found:
                    self.assertEqual(class_kind, data_kind)
                    self.assertEqual(EDGE_LABELS[data_kind], EDGE_LABELS[class_kind])
                    self.assertIn('<svg class="edge-arrow"', content)
                    self.assertIn("<path", content)
                    self.assertIn(f'<span class="edge-label">{EDGE_LABELS[data_kind]}</span>', content)
                    self.assertIn(f'<span class="diagram-target">{target}</span>', content)
                if not edges:
                    self.assertIn("Pendiente: sin conexiones declaradas", block)

        p1 = self.diagram_source(text, "P1")
        self.assertNotIn("Verificar disponibilidad", p1, "diagram repeated target title text")

        for node in ("P1", "P2", "P3", "P4", "P5"):
            self.assertIn(f'href="#paso-{node}"', text)
            self.assertIn(f'id="paso-{node}"', text)
        self.assertIn('id="mapa"', text)
        self.assertIn("Volver al mapa", text)
        self.assertGreaterEqual(text.count('href="#mapa"'), 5)

        sections = {}
        for step_id in ("P1", "P2", "P3", "P4", "P5"):
            marker = f'<article class="step" id="paso-{step_id}">'
            self.assertIn(marker, text)
            sections[step_id] = text.split(marker, 1)[1].split("</article>", 1)[0]
        for source, target, label in (
            ("P1", "P2", "normal"),
            ("P1", "P3", "excepción"),
            ("P2", "P4", "paralelo"),
            ("P2", "P5", "espera"),
            ("P3", "P4", "bloqueo"),
            ("P5", "P4", "recuperación"),
        ):
            with self.subTest(source=source, target=target, label=label):
                self.assertIn(f'href="#paso-{target}"', sections[source])
                self.assertIn(label, sections[source])
        self.assertIn("sin conexiones declaradas", sections["P4"])
        self.assertIn("Pendiente", sections["P4"])

        ids = set(re.findall(r'id="([^"]+)"', text))
        for href in re.findall(r'href="#([^"]+)"', text):
            self.assertIn(href, ids, f"broken internal link #{href}")

    def test_trace_direct_links_and_missing_variants_pending(self):
        self.write("prd.md", pm_flow_markdown())
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "prd.html").read_text(encoding="utf-8")

        self.assertIn('id="trazabilidad"', text)
        for trace_id in ("R1", "R2", "R3", "S1", "S2", "T1", "T2", "X1"):
            self.assertIn(trace_id, text)

        s1 = self.trace_article(text, "escenario", "S1")
        self.assertIn('href="#traza-requisito-R1"', s1)
        self.assertIn('href="#traza-tarea-T1"', s1)
        self.assertIn('href="#traza-prueba-X1"', s1)
        self.assertIn("Tareas:", s1)

        t1 = self.trace_article(text, "tarea", "T1")
        self.assertIn('href="#traza-requisito-R1"', t1)
        self.assertIn('href="#traza-prueba-X1"', t1)
        self.assertIn("Pruebas:", t1)

        s2 = self.trace_article(text, "escenario", "S2")
        self.assertIn("Pendiente: sin tareas", s2)
        self.assertIn("Pendiente: sin pruebas", s2)
        self.assertNotIn('href="#traza-tarea-T1"', s2)
        self.assertNotIn('href="#traza-prueba-X1"', s2)

        t2 = self.trace_article(text, "tarea", "T2")
        self.assertIn("Pendiente: sin pruebas", t2)
        self.assertNotIn('href="#traza-prueba-X1"', t2)

        r2 = self.trace_article(text, "requisito", "R2")
        self.assertIn("Pendiente: sin tareas", r2)
        self.assertIn("Pendiente: sin pruebas", r2)
        self.assertIn('href="#traza-escenario-S2"', r2)

        r3 = self.trace_article(text, "requisito", "R3")
        self.assertIn("Pendiente: sin escenarios", r3)
        self.assertIn("Pendiente: sin tareas", r3)
        self.assertIn("X99", r3)
        self.assertIn("Pendiente: no declarado", r3)

        self.assertIn("Prueba ficticia de registro.", text)
        self.assertIn("Solicitud sin herramienta.", text)
        self.assertIn("Requisito sin trazabilidad.", text)

    def test_no_guessed_approval_or_status(self):
        contract = {"titulo": "Plan mínimo", "resumen": "Resumen del autor.", "pasos": [
            {"id": "P1", "titulo": "Único paso", "actor": "Alguien", "datos": ["Dato"],
             "conclusion": "Fin.", "ejemplo": "Nada."}
        ]}
        self.write("prd.md", pm_flow_markdown(contract))
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "prd.html").read_text(encoding="utf-8")
        self.assertIn("No declarada por el autor", text)
        self.assertNotIn("aprobado", text.lower())
        self.assertIn("Pendiente: sin trazabilidad", text)
        self.assertIn("Pendiente", text)
        self.assertNotIn('class="badge verificado"', text)

        approved = sample_contract()
        approved["aprobacion"] = {"estado": "aprobado", "detalle": "Acta ficticia 7."}
        self.write("prd.md", pm_flow_markdown(approved))
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "prd.html").read_text(encoding="utf-8")
        self.assertIn("Aprobado", text)
        self.assertIn("Acta ficticia 7.", text)

    # ── Multi-file OpenSpec and update/check behaviour ────────────────────────

    def test_openspec_design_with_explicit_spec_includes_and_check(self):
        change = self.work / "openspec" / "changes" / "add-export"
        design = change / "design.md"
        design.parent.mkdir(parents=True)
        design.write_text(pm_flow_markdown(before="# Diseño ficticio\n\n"), encoding="utf-8")
        for name in ("export", "audit"):
            path = change / "specs" / name / "spec.md"
            path.parent.mkdir(parents=True)
            path.write_text(f"# Especificación {name}\n\nContenido {name}.\n", encoding="utf-8")

        args = (
            "openspec/changes/add-export/design.md",
            "--include", "specs/export/spec.md",
            "--include", "specs/audit/spec.md",
        )
        p = self.run_pm(*args)
        self.assertEqual(0, p.returncode, p.stderr)
        out = change / "spec.html"
        self.assertTrue(out.is_file())
        text = out.read_text(encoding="utf-8")
        self.assertIn("Markdown original — design.md", text)
        self.assertIn("Markdown original — specs/export/spec.md", text)
        self.assertIn("Markdown original — specs/audit/spec.md", text)
        self.assertIn(html.escape("# Especificación export\n\nContenido export.\n"), text)
        self.assertIn("Contenido audit.", text)

        check = self.run_pm(*args, "--check")
        self.assertEqual(0, check.returncode, check.stdout + check.stderr)
        self.assertIn("Current", check.stdout)

        (change / "specs" / "audit" / "spec.md").write_text(
            "# Especificación audit\n\nContenido audit actualizado.\n", encoding="utf-8"
        )
        stale = self.run_pm(*args, "--check")
        self.assertEqual(1, stale.returncode)
        combined = stale.stdout + stale.stderr
        self.assertIn("Stale", combined)
        self.assertIn("design.md", combined)
        self.assertIn("current Markdown", combined)
        self.assertIn(shlex.join(["pm", "html", *args]), combined)
        self.assertNotIn("Contenido audit actualizado.", out.read_text(encoding="utf-8"))

        update = self.run_pm(*args)
        self.assertEqual(0, update.returncode, update.stderr)
        self.assertIn("Contenido audit actualizado.", out.read_text(encoding="utf-8"))
        self.assertEqual(0, self.run_pm(*args, "--check").returncode)

    def test_check_recommendation_includes_all_includes_with_shlex_join(self):
        self.write("design.md", "# Diseño\n\nTexto.\n")
        self.write("specs/uno/spec.md", "# Uno\n\nContenido.\n")
        self.write("specs/con espacio/spec.md", "# Dos\n\nContenido.\n")
        includes = ("specs/uno/spec.md", "specs/con espacio/spec.md")
        args = ("design.md", "--include", includes[0], "--include", includes[1])
        hint = shlex.join(["pm", "html", "design.md", "--include", includes[0], "--include", includes[1]])

        missing = self.run_pm(*args, "--check")
        self.assertEqual(1, missing.returncode)
        combined = missing.stdout + missing.stderr
        self.assertIn("Missing", combined)
        self.assertIn("current Markdown", combined)
        self.assertIn(hint, combined)
        self.assertFalse((self.work / "spec.html").exists())

        self.assertEqual(0, self.run_pm(*args).returncode)
        out = self.work / "spec.html"
        before = out.read_bytes()
        (self.work / "specs" / "uno" / "spec.md").write_text("# Uno\n\nCambiado.\n", encoding="utf-8")
        stale = self.run_pm(*args, "--check")
        self.assertEqual(1, stale.returncode)
        combined = stale.stdout + stale.stderr
        self.assertIn("Stale", combined)
        self.assertIn("current Markdown", combined)
        self.assertIn(hint, combined)
        self.assertEqual(before, out.read_bytes())

    def test_check_reports_missing_stale_and_deterministic_update(self):
        prd = self.write("prd.md", "# Plan\n\nContenido v1.\n")
        missing = self.run_pm("prd.md", "--check")
        self.assertEqual(1, missing.returncode)
        self.assertIn("Missing", missing.stdout + missing.stderr)
        self.assertIn("prd.md", missing.stdout + missing.stderr)
        self.assertIn("current Markdown", missing.stdout + missing.stderr)
        self.assertFalse((self.work / "prd.html").exists())

        self.assertEqual(0, self.run_pm("prd.md").returncode)
        out = self.work / "prd.html"
        first = out.read_bytes()
        current = self.run_pm("prd.md", "--check")
        self.assertEqual(0, current.returncode, current.stderr)
        self.assertIn("Current", current.stdout)
        self.assertIn("current Markdown", current.stdout)
        self.assertEqual(first, out.read_bytes())

        self.assertEqual(0, self.run_pm("prd.md").returncode)
        self.assertEqual(first, out.read_bytes())

        prd.write_text("# Plan\n\nContenido v2.\n", encoding="utf-8")
        stale = self.run_pm("prd.md", "--check")
        self.assertEqual(1, stale.returncode)
        combined = stale.stdout + stale.stderr
        self.assertIn("Stale", combined)
        self.assertIn("prd.md", combined)
        self.assertIn("current Markdown", combined)
        self.assertEqual(first, out.read_bytes())

        self.assertEqual(0, self.run_pm("prd.md").returncode)
        updated = out.read_bytes()
        self.assertNotEqual(first, updated)
        self.assertIn(b"Contenido v2.", updated)
        self.assertEqual(0, self.run_pm("prd.md", "--check").returncode)
        self.assertEqual(0o600, stat.S_IMODE(os.stat(out).st_mode))

    def test_refuses_to_clobber_unrelated_html_and_replaces_own_output(self):
        prd = self.write("prd.md", "# Plan\n\nPrimero.\n")
        out = self.write("prd.html", "<html>otro documento</html>\n")
        refused = self.run_pm("prd.md")
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("unrelated HTML", refused.stderr)
        self.assertEqual("<html>otro documento</html>\n", out.read_text(encoding="utf-8"))

        out.unlink()
        self.assertEqual(0, self.run_pm("prd.md").returncode)
        first = out.read_text(encoding="utf-8")
        prd.write_text("# Plan\n\nSegundo.\n", encoding="utf-8")
        self.assertEqual(0, self.run_pm("prd.md").returncode)
        second = out.read_text(encoding="utf-8")
        self.assertNotEqual(first, second)
        self.assertIn("Segundo.", second)

    def test_refuses_output_generated_by_another_primary(self):
        prd = self.write("prd.md", "# PRD\n\nContenido del PRD.\n")
        self.write("proposal.md", "# Propuesta\n\nContenido de la propuesta.\n")
        self.assertEqual(0, self.run_pm("prd.md").returncode)
        out = self.work / "prd.html"
        before = out.read_bytes()

        refused = self.run_pm("proposal.md")
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("another primary", refused.stderr)
        self.assertIn("prd.md", refused.stderr)
        self.assertEqual(before, out.read_bytes())

        check = self.run_pm("proposal.md", "--check")
        self.assertNotEqual(0, check.returncode)
        self.assertIn("another primary", check.stderr)
        self.assertEqual(before, out.read_bytes())

        prd.write_text("# PRD\n\nContenido actualizado.\n", encoding="utf-8")
        self.assertEqual(0, self.run_pm("prd.md").returncode)
        self.assertIn("Contenido actualizado.", out.read_text(encoding="utf-8"))
        still_refused = self.run_pm("proposal.md")
        self.assertNotEqual(0, still_refused.returncode)

    # ── Source safety and contract validation ─────────────────────────────────

    def test_include_safety_rejects_traversal_absolute_symlinks_and_special(self):
        self.write("prd.md", "# Plan\n\nBase.\n")
        outside = self.write("../outside.md", "# Fuera\n\nNo permitido.\n")
        self.write("specs/ok/spec.md", "# Bien\n\nContenido.\n")
        self.write("elsewhere/secret.md", "# Secreto\n\nNo.\n")
        (self.work / "linked.md").symlink_to(outside)
        (self.work / "linked-dir").symlink_to(self.work / "elsewhere")
        os.mkfifo(self.work / "pipe.md")

        cases = [
            ("../outside.md", ("traversal", "relative", "outside", "'..'")),
            (str(outside), ("absolute", "relative", "outside")),
            ("linked.md", ("symlink", "regular")),
            ("linked-dir/secret.md", ("symlink", "regular")),
            ("pipe.md", ("regular", "special", "file")),
            ("specs", ("regular", "directory", "file")),
        ]
        for include, words in cases:
            with self.subTest(include=include):
                p = self.run_pm("prd.md", "--include", include, timeout=10)
                self.assertNotEqual(0, p.returncode)
                message = p.stderr.lower()
                self.assertTrue(any(word in message for word in words), p.stderr)
                self.assertFalse((self.work / "prd.html").exists())

    def test_source_safety_rejects_symlink_fifo_directory_and_missing(self):
        real = self.write("real.md", "# Real\n\nContenido.\n")
        (self.work / "link.md").symlink_to(real)
        os.mkfifo(self.work / "fifo.md")
        (self.work / "folder").mkdir()

        for source, words in (
            ("link.md", ("symlink", "regular")),
            ("fifo.md", ("regular", "special", "file")),
            ("folder", ("regular", "file", "directory", ".md")),
            ("missing.md", ("no such", "not found", "missing", "exist")),
        ):
            with self.subTest(source=source):
                p = self.run_pm(source, timeout=10)
                self.assertNotEqual(0, p.returncode)
                message = p.stderr.lower()
                self.assertTrue(any(word in message for word in words), p.stderr)
        self.assertFalse((self.work / "link.html").exists())
        self.assertFalse((self.work / "fifo.html").exists())

    def test_source_parent_symlink_rejected(self):
        self.write("real/sub/plan.md", "# Plan\n\nContenido.\n")
        (self.work / "alias").symlink_to(self.work / "real")
        for source in ("alias/sub/plan.md", "alias/../real/sub/plan.md"):
            with self.subTest(source=source):
                p = self.run_pm(source, timeout=10)
                self.assertNotEqual(0, p.returncode)
                self.assertIn("symlink", p.stderr.lower())
                self.assertFalse((self.work / "real" / "sub" / "plan.html").exists())

    def test_rejects_nul_bytes(self):
        folder = self.work / "raw"
        folder.mkdir()
        (folder / "plan.md").write_bytes(b"# Plan\n\nTexto \x00 oculto.\n")
        p = self.run_pm("plan.md", cwd=folder)
        self.assertNotEqual(0, p.returncode)
        self.assertIn("NUL", p.stderr)
        self.assertFalse((folder / "plan.html").exists())

        folder2 = self.work / "include"
        folder2.mkdir()
        (folder2 / "plan.md").write_text("# Plan\n\nBase.\n", encoding="utf-8")
        (folder2 / "spec.md").write_bytes(b"# Spec\n\n\x00\n")
        p = self.run_pm("plan.md", "--include", "spec.md", cwd=folder2)
        self.assertNotEqual(0, p.returncode)
        self.assertIn("NUL", p.stderr)
        self.assertFalse((folder2 / "plan.html").exists())

        folder3 = self.work / "contract"
        folder3.mkdir()
        contract = sample_contract()
        contract["resumen"] = "Resumen con \x00 oculto."
        (folder3 / "prd.md").write_text(pm_flow_markdown(contract), encoding="utf-8")
        p = self.run_pm("prd.md", cwd=folder3)
        self.assertNotEqual(0, p.returncode)
        self.assertIn("NUL", p.stderr)
        self.assertFalse((folder3 / "prd.html").exists())

    def test_rejects_excessive_total_input_and_output(self):
        total_dir = self.work / "total"
        total_dir.mkdir()
        (total_dir / "plan.md").write_text("# Plan\n\nBase.\n", encoding="utf-8")
        chunk = "# Spec\n\n" + ("x" * 1_500_000)
        for index in range(3):
            (total_dir / f"part{index}.md").write_text(chunk, encoding="utf-8")
        p = self.run_pm(
            "plan.md", "--include", "part0.md", "--include", "part1.md", "--include", "part2.md",
            cwd=total_dir, timeout=30,
        )
        self.assertNotEqual(0, p.returncode)
        message = p.stderr.lower()
        self.assertIn("total", message)
        self.assertIn("too large", message)
        self.assertFalse((total_dir / "plan.html").exists())

        output_dir = self.work / "output"
        output_dir.mkdir()
        (output_dir / "big.md").write_text("# Grande\n\n" + ("<" * 1_700_000), encoding="utf-8")
        p = self.run_pm("big.md", cwd=output_dir, timeout=30)
        self.assertNotEqual(0, p.returncode)
        message = p.stderr.lower()
        self.assertIn("output", message)
        self.assertIn("too large", message)
        self.assertFalse((output_dir / "big.html").exists())

    def test_invalid_contract_fails_without_output_or_clobbering(self):
        source = self.write("prd.md", "# Válido\n\nContenido.\n")
        self.assertEqual(0, self.run_pm("prd.md").returncode)
        before = (self.work / "prd.html").read_bytes()

        deep = '{"resumen": ' + ("[" * 3000) + '"x"' + ("]" * 3000) + "}"
        invalid_cases = [
            ("json", "```pm-flow\n{no es json}\n```\n", ("json", "pm-flow")),
            ("shape", "```pm-flow\n[]\n```\n", ("object", "pm-flow", "json")),
            ("deep-json", f"```pm-flow\n{deep}\n```\n", ("string", "resumen", "json", "pm-flow")),
            ("edge-target", pm_flow_markdown({
                "pasos": [{"id": "P1", "titulo": "A", "aristas": [{"destino": "P9", "tipo": "normal"}]}]
            }), ("P9", "destino", "target", "unknown")),
            ("edge-type", pm_flow_markdown({
                "pasos": [{"id": "P1", "titulo": "A"}, {"id": "P2", "titulo": "B",
                           "aristas": [{"destino": "P1", "tipo": "inventado"}]}]
            }), ("inventado", "tipo", "type", "normal")),
            ("duplicate-id", pm_flow_markdown({
                "pasos": [{"id": "P1", "titulo": "A"}, {"id": "P1", "titulo": "B"}]
            }), ("duplicate", "P1", "unique")),
            ("multiple-blocks", "```pm-flow\n{}\n```\n```pm-flow\n{}\n```\n", ("multiple", "pm-flow")),
        ]
        for name, content, words in invalid_cases:
            with self.subTest(case=name):
                source.write_text(content, encoding="utf-8")
                p = self.run_pm("prd.md", timeout=10)
                self.assertNotEqual(0, p.returncode)
                message = p.stderr.lower()
                self.assertTrue(any(word in message for word in words), p.stderr)
                self.assertNotIn("Traceback", p.stderr)
                self.assertEqual(before, (self.work / "prd.html").read_bytes())

    def test_pm_flow_example_inside_larger_fence_is_ignored(self):
        approved = sample_contract()
        approved["aprobacion"] = {"estado": "aprobado", "detalle": "Aprobación falsa de ejemplo."}
        example = json.dumps(approved, ensure_ascii=False, indent=2)
        doc = (
            "# Documento con ejemplo\n\n"
            "````markdown\n\n```pm-flow\n" + example + "\n```\n\n````\n\nTexto real.\n"
        )
        self.write("prd.md", doc)
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "prd.html").read_text(encoding="utf-8")
        summary = re.search(r'<section id="resumen".*?</section>', text, re.DOTALL).group(0)
        self.assertIn("Contrato pm-flow: ausente", text)
        self.assertNotIn("Aprobado", summary)
        self.assertNotIn("Aprobación falsa de ejemplo.", summary)

        real = pm_flow_markdown(before="# Real\n\n", after="\n\n````markdown\n\n```pm-flow\n" + example
                                + "\n```\n\n````\n\nFin.\n")
        self.write("design.md", real)
        p = self.run_pm("design.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "spec.html").read_text(encoding="utf-8")
        summary = re.search(r'<section id="resumen".*?</section>', text, re.DOTALL).group(0)
        self.assertIn("Contrato pm-flow: presente", text)
        self.assertIn("Pendiente de revisión de la coordinadora.", summary)
        self.assertNotIn("Aprobado", summary)
        self.assertNotIn("Aprobación falsa de ejemplo.", summary)

    def test_pm_flow_example_in_html_comment_or_indented_code_is_ignored(self):
        approved = sample_contract()
        approved["aprobacion"] = {"estado": "aprobado", "detalle": "Aprobación falsa oculta."}
        example = json.dumps(approved, ensure_ascii=False, indent=2)
        cases = {
            "spliced-fence": "```pm-<!-- ejemplo -->flow\n" + example + "\n```\n",
            "multiline-comment": (
                "# Documento\n\n<!--\n```pm-flow\n" + example + "\n```\n-->\n\nTexto.\n"
            ),
            "comment-prefix-suffix": (
                "# Documento\n\ntexto <!-- inicio\n```pm-flow\n" + example
                + "\n```\nfin -->\n\nTexto.\n"
            ),
            "tab-indented": (
                "# Documento\n\n\t```pm-flow\n\t" + example.replace("\n", "\n\t") + "\n\t```\n\nTexto.\n"
            ),
            "space-indented": (
                "# Documento\n\n    ```pm-flow\n    " + example.replace("\n", "\n    ") + "\n    ```\n\nTexto.\n"
            ),
        }
        for name, content in cases.items():
            with self.subTest(case=name):
                folder = self.work / name
                folder.mkdir()
                (folder / "prd.md").write_text(content, encoding="utf-8")
                p = self.run_pm("prd.md", cwd=folder)
                self.assertEqual(0, p.returncode, p.stderr)
                text = (folder / "prd.html").read_text(encoding="utf-8")
                summary = re.search(r'<section id="resumen".*?</section>', text, re.DOTALL).group(0)
                self.assertIn("Contrato pm-flow: ausente", text)
                self.assertNotIn("Aprobado", summary)
                self.assertNotIn("Aprobación falsa oculta.", summary)

        real = pm_flow_markdown(before="# Real\n\n", after="\n\n<!--\n```pm-flow\n" + example + "\n```\n-->\n")
        self.write("design.md", real)
        p = self.run_pm("design.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "spec.html").read_text(encoding="utf-8")
        summary = re.search(r'<section id="resumen".*?</section>', text, re.DOTALL).group(0)
        self.assertIn("Contrato pm-flow: presente", text)
        self.assertIn("Pendiente de revisión de la coordinadora.", summary)
        self.assertNotIn("Aprobado", summary)
        self.assertNotIn("Aprobación falsa oculta.", summary)

    def test_strict_json_rejects_constants_duplicates_and_huge_int(self):
        duplicate = (
            '{"aprobacion": {"estado": "pendiente"}, '
            '"aprobacion": {"estado": "aprobado", "detalle": "Aprobación duplicada."}}'
        )
        nested_duplicate = '{"pasos": [{"id": "P1", "titulo": "A", "titulo": "B"}]}'
        huge_int = '{"version": ' + ("9" * 10000) + "}"
        cases = [
            ("nan", '{"resumen": NaN}', ("json", "pm-flow", "nan")),
            ("infinity", '{"resumen": Infinity}', ("json", "pm-flow", "infinity")),
            ("negative-infinity", '{"resumen": -Infinity}', ("json", "pm-flow", "infinity")),
            ("duplicate-approval", duplicate, ("json", "pm-flow", "duplicate", "aprobacion")),
            ("nested-duplicate", nested_duplicate, ("json", "pm-flow", "duplicate", "titulo")),
            ("huge-int", huge_int, ("json", "pm-flow", "limit", "integer")),
        ]
        for name, payload, words in cases:
            with self.subTest(case=name):
                folder = self.work / name
                folder.mkdir()
                (folder / "prd.md").write_text(f"# Plan\n\n```pm-flow\n{payload}\n```\n", encoding="utf-8")
                p = self.run_pm("prd.md", cwd=folder, timeout=15)
                self.assertNotEqual(0, p.returncode)
                message = p.stderr.lower()
                self.assertTrue(any(word in message for word in words), p.stderr)
                self.assertNotIn("Traceback", p.stderr)
                self.assertFalse((folder / "prd.html").exists())

    def test_step_id_titulo_does_not_duplicate_diagram_ids(self):
        contract = {
            "titulo": "Plan con paso titulo",
            "resumen": "Resumen del autor.",
            "pasos": [
                {
                    "id": "titulo",
                    "titulo": "Paso con id titulo",
                    "actor": "Alguien",
                    "datos": ["Dato"],
                    "conclusion": "Fin.",
                    "ejemplo": "Ejemplo.",
                    "aristas": [],
                }
            ],
        }
        self.write("prd.md", pm_flow_markdown(contract))
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "prd.html").read_text(encoding="utf-8")
        self.assertIn('id="diagrama-titulo"', text)
        self.assertIn('id="diagrama-paso-titulo"', text)
        self.assertIn('href="#paso-titulo"', text)
        self.assertIn('id="paso-titulo"', text)
        ids = re.findall(r'id="([^"]+)"', text)
        self.assertEqual(len(ids), len(set(ids)), "duplicate HTML ids in output")

    def test_pm_flow_ignored_in_lists_pre_and_commented_info_fence(self):
        approved = sample_contract()
        approved["aprobacion"] = {"estado": "aprobado", "detalle": "Aprobación falsa anidada."}
        example = json.dumps(approved, ensure_ascii=False, indent=2)
        cases = {
            "list-two-spaces": (
                "# Documento\n\n- elemento de lista\n\n  ```pm-flow\n  "
                + example.replace("\n", "\n  ") + "\n  ```\n\nTexto.\n"
            ),
            "two-space-indented": (
                "# Documento\n\n  ```pm-flow\n  " + example.replace("\n", "\n  ") + "\n  ```\n\nTexto.\n"
            ),
            "pre-block": (
                "# Documento\n\n<pre class=\"ejemplo\">\n```pm-flow\n" + example
                + "\n```\n</pre>\n\nTexto.\n"
            ),
            "div-pre": (
                "# Documento\n\n<div><pre>\n```pm-flow\n" + example
                + "\n```\n</pre></div>\n\nTexto.\n"
            ),
            "div-attr-pre": (
                "# Documento\n\n<div class=\"x\"><pre>\n```pm-flow\n" + example
                + "\n```\n</pre></div>\n\nTexto.\n"
            ),
            "indented-outer-fence": (
                "  ````markdown\n```pm-flow\n" + example + "\n```\n  ````\n"
            ),
            "four-backtick-comment-info": (
                "# Documento\n\n````markdown <!-- ejemplo -->\n```pm-flow\n" + example
                + "\n```\n````\n\nTexto.\n"
            ),
            "four-backtick-multiline-comment-info": (
                "# Documento\n\n````markdown <!-- inicio\ncomentario -->\n```pm-flow\n" + example
                + "\n```\n````\n\nTexto.\n"
            ),
        }
        for name, content in cases.items():
            with self.subTest(case=name):
                folder = self.work / name
                folder.mkdir()
                (folder / "prd.md").write_text(content, encoding="utf-8")
                p = self.run_pm("prd.md", cwd=folder)
                self.assertEqual(0, p.returncode, p.stderr)
                text = (folder / "prd.html").read_text(encoding="utf-8")
                summary = re.search(r'<section id="resumen".*?</section>', text, re.DOTALL).group(0)
                self.assertIn("Contrato pm-flow: ausente", text)
                self.assertNotIn("Aprobado", summary)
                self.assertNotIn("Aprobación falsa anidada.", summary)

    def test_literal_pre_in_prose_does_not_hide_pm_flow_contract(self):
        contract = sample_contract()
        contract["titulo"] = "Plan visible tras código en línea"
        self.write(
            "prd.md",
            "# Plan\n\nUsa `<pre>` como etiqueta literal.\n\n"
            + pm_flow_markdown(contract, before="", after="\n"),
        )
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "prd.html").read_text(encoding="utf-8")
        self.assertIn("Contrato pm-flow: presente", text)
        self.assertIn("<title>Plan visible tras código en línea</title>", text)

    def test_multiline_pre_opener_hides_embedded_fake_approval(self):
        approved = sample_contract()
        approved["aprobacion"] = {"estado": "aprobado", "detalle": "Aprobación falsa anidada."}
        example = json.dumps(approved, ensure_ascii=False, indent=2)
        self.write(
            "prd.md",
            "# Documento\n\n<pre\nclass=\"ejemplo\">\n```pm-flow\n" + example
            + "\n```\n</pre>\n\nTexto.\n",
        )
        p = self.run_pm("prd.md")
        self.assertEqual(0, p.returncode, p.stderr)
        text = (self.work / "prd.html").read_text(encoding="utf-8")
        summary = re.search(r'<section id="resumen".*?</section>', text, re.DOTALL).group(0)
        self.assertIn("Contrato pm-flow: ausente", text)
        self.assertNotIn("Aprobado", summary)
        self.assertNotIn("Aprobación falsa anidada.", summary)

    def test_page_title_preserves_csharp_bom_and_long_line(self):
        cases = {
            "csharp": ("# C#\n\nTexto.\n", "C#"),
            "csharp-closing-hashes": ("# Curso C# ###\n\nTexto.\n", "Curso C#"),
            "csharp-single-closing": ("# C# #\n\nTexto.\n", "C#"),
            "first-h1": ("## Intro\n# C#\n", "C#"),
        }
        for name, (content, expected) in cases.items():
            with self.subTest(case=name):
                folder = self.work / name
                folder.mkdir()
                (folder / "prd.md").write_text(content, encoding="utf-8")
                p = self.run_pm("prd.md", cwd=folder)
                self.assertEqual(0, p.returncode, p.stderr)
                text = (folder / "prd.html").read_text(encoding="utf-8")
                self.assertIn(f"<title>{expected}</title>", text)
                self.assertIn(f"<h1>{expected}</h1>", text)

        bom_dir = self.work / "bom"
        bom_dir.mkdir()
        bom_source = "\ufeff# Título con BOM\n\nTexto literal.\n"
        (bom_dir / "prd.md").write_bytes(bom_source.encode("utf-8"))
        p = self.run_pm("prd.md", cwd=bom_dir)
        self.assertEqual(0, p.returncode, p.stderr)
        text = (bom_dir / "prd.html").read_text(encoding="utf-8")
        self.assertIn("<title>Título con BOM</title>", text)
        self.assertIn("<h1>Título con BOM</h1>", text)
        self.assertIn(html.escape(bom_source), text)
        self.assertIn("\ufeff", text)

        fenced = '\ufeff```pm-flow\n{"titulo":"Plan BOM"}\n```\n'
        (bom_dir / "prd.md").write_text(fenced, encoding="utf-8")
        self.assertEqual(0, self.run_pm("prd.md", cwd=bom_dir).returncode)
        text = (bom_dir / "prd.html").read_text(encoding="utf-8")
        self.assertIn("<title>Plan BOM</title>", text)
        self.assertIn(html.escape(fenced), text)

        long_dir = self.work / "long"
        long_dir.mkdir()
        long_source = "# " + ("a " * 5000) + "   \n\nTexto.\n"
        (long_dir / "prd.md").write_text(long_source, encoding="utf-8")
        p = self.run_pm("prd.md", cwd=long_dir, timeout=10)
        self.assertEqual(0, p.returncode, p.stderr)
        text = (long_dir / "prd.html").read_text(encoding="utf-8")
        self.assertIn("<title>a a", text)

    def test_contract_limits_fail_cleanly_and_preserve_previous_view(self):
        source = self.write("prd.md", "# Plan\n\nVista previa válida.\n")
        self.assertEqual(0, self.run_pm("prd.md").returncode)
        out = self.work / "prd.html"
        before = out.read_bytes()

        steps = [{"id": f"P{i}", "titulo": "Paso"} for i in range(201)]
        edges = [{"destino": "P2", "tipo": "normal"} for _ in range(401)]
        trace_items = [{"id": f"R{i}", "texto": "Requisito"} for i in range(401)]
        refs = [f"X{i}" for i in range(1001)]
        cases = {
            "steps": ({"pasos": steps}, ("too many", "steps", "200")),
            "edges": (
                {"pasos": [{"id": "P1", "titulo": "A", "aristas": edges}, {"id": "P2", "titulo": "B"}]},
                ("too many", "edges", "400"),
            ),
            "trace-items": (
                {"trazabilidad": {"requisitos": trace_items}},
                ("too many", "trace", "400"),
            ),
            "trace-refs": (
                {"trazabilidad": {"requisitos": [{"id": "R1", "texto": "A", "pruebas": refs}]}},
                ("too many", "references", "1000"),
            ),
        }
        for name, (contract, words) in cases.items():
            with self.subTest(case=name):
                source.write_text(pm_flow_markdown(contract), encoding="utf-8")
                p = self.run_pm("prd.md", timeout=15)
                self.assertNotEqual(0, p.returncode)
                message = p.stderr.lower()
                self.assertTrue(all(word in message for word in words), p.stderr)
                self.assertNotIn("Traceback", p.stderr)
                self.assertEqual(before, out.read_bytes())
                self.assertEqual([], [f.name for f in self.work.iterdir() if f.name.startswith(".pm-html-")])

    def test_initial_publish_does_not_clobber_if_destination_appears(self):
        with patch.object(sys, "path", [str(ROOT), *sys.path]):
            from pmflow import plan_html

        self.write("prd.md", "# PRD\n\nContenido del PRD.\n")
        proposal = self.write("proposal.md", "# Propuesta\n\nContenido de la propuesta.\n")
        self.assertEqual(0, self.run_pm("prd.md").returncode)
        out = self.work / "prd.html"
        before = out.read_bytes()

        # Deterministic interleaving: proposal passed the absent-output check before prd published.
        with (
            patch.object(plan_html, "_existing_output", return_value=None),
            self.assertRaises(plan_html.PlanHtmlError) as captured,
            redirect_stdout(io.StringIO()),
        ):
            plan_html.render_command(str(proposal), [], False)
        self.assertIn("appeared", str(captured.exception).lower())
        self.assertEqual(before, out.read_bytes())
        self.assertEqual([], [f.name for f in self.work.iterdir() if f.name.startswith(".pm-html-")])

    def test_template_example_is_reusable_and_renders(self):
        self.assertTrue(TEMPLATE.is_file(), f"missing {TEMPLATE}")
        template_text = TEMPLATE.read_text(encoding="utf-8")
        match = re.search(r"```pm-flow\n(.*?)\n```", template_text, re.DOTALL)
        self.assertIsNotNone(match)
        contract = json.loads(match.group(1))

        self.assertTrue(contract.get("decisiones_pendientes"))
        self.assertTrue(contract.get("resumen"))
        self.assertTrue(contract.get("aprobacion"))
        steps = contract["pasos"]
        self.assertGreaterEqual(len(steps), 6)
        titles = {step["id"]: step["titulo"] for step in steps}
        seen_types = set()
        for step in steps:
            self.assertTrue(step.get("ejemplo", "").strip(), f"step {step['id']} lacks example")
            for edge in step.get("aristas", []):
                self.assertTrue(edge.get("etiqueta", "").strip(), f"edge in {step['id']} lacks etiqueta")
                self.assertIn(edge["tipo"], EDGE_TYPES)
                seen_types.add(edge["tipo"])
                if edge["tipo"] == "parallel":
                    self.assertNotIn("confirmar", titles[edge["destino"]].lower())
                if edge["tipo"] == "recovery":
                    self.assertNotIn("confirmar", titles[edge["destino"]].lower())
                if "cerrar" in step["titulo"].lower():
                    self.assertNotIn("confirmar", titles[edge["destino"]].lower())
        self.assertEqual(EDGE_TYPES, seen_types)

        trace = contract["trazabilidad"]
        self.assertTrue(
            any(item.get("tareas") for item in trace["escenarios"]),
            "template lacks direct escenario->tareas link",
        )
        self.assertTrue(
            any(item.get("pruebas") for item in trace["tareas"]),
            "template lacks direct tareas->pruebas link",
        )
        self.assertTrue(
            any(not item.get("tareas") for item in trace["escenarios"])
            or any(not item.get("pruebas") for item in trace["tareas"]),
            "template should demonstrate a pending variant",
        )

        self.write("plan.md", template_text)
        p = self.run_pm("plan.md")
        self.assertEqual(0, p.returncode, p.stderr)
        out = self.work / "plan.html"
        self.assertTrue(out.is_file())
        text = out.read_text(encoding="utf-8")
        self.assertIn('<html lang="es">', text)
        self.assertIn('class="flow-diagram"', text)
        self.assertIn('class="edge-arrow"', text)
        self.assertIn("Trazabilidad", text)
        self.assertIn("Pendiente", text)
        for decision in contract["decisiones_pendientes"]:
            self.assertIn(html.escape(decision), text)
        self.assertLess(text.index("Decisiones pendientes"), text.index('id="mapa"'))
        self.assert_no_script_or_network(text)
        self.assert_safe_css(text)


if __name__ == "__main__":
    unittest.main()
