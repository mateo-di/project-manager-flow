"""Render Markdown plan files as self-contained Spanish HTML (`pm html`)."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shlex
import stat
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

from .plan_markdown import extract_lead, render_markdown_reading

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
ROLE_INFO = {
    "prd": {
        "label": "PRD",
        "stage": "Por qué y qué",
        "question": "¿Por qué hace falta este cambio y qué obtiene la persona que lo usa?",
        "outcome": "El problema, las decisiones abiertas, el alcance y el resultado observable.",
    },
    "spec": {
        "label": "Especificación",
        "stage": "Cómo",
        "question": "¿Cómo debe funcionar la solución y qué contratos, datos y fallas cubre?",
        "outcome": "La arquitectura, las reglas, los casos límite y la recuperación.",
    },
    "workplan": {
        "label": "Plan de trabajo",
        "stage": "Ejecución y validación",
        "question": "¿En qué orden se ejecuta, quién responde y cómo se comprueba el resultado?",
        "outcome": "Las tareas, sus dependencias reales, los chequeos y la entrega.",
    },
    "plan": {
        "label": "Plan",
        "stage": "Lectura",
        "question": "¿Qué problema resuelve, cómo se ejecuta y cómo se valida este documento?",
        "outcome": "Decisiones, flujo, trazabilidad y fuentes exactas del plan.",
    },
}
SERIES_STAGES = {
    "prd": "Por qué y qué",
    "spec": "Cómo funciona",
    "workplan": "Ejecución y validación",
}
SERIES_SHORT_ROLES = {"prd": "PRD", "spec": "Spec", "workplan": "Plan"}
ROLE_FILES = {
    "prd": ("prd", "proposal"),
    "spec": ("design", "spec", "spec-dev"),
    "workplan": ("tasks", "workplan"),
}
ROLE_ERROR_LABELS = {"prd": "PRD", "spec": "--series SPEC", "workplan": "--series WORKPLAN"}
ROLE_HINTS = {
    "prd": "prd.md or proposal.md",
    "spec": "design.md, spec.md, spec-dev.md or spec-<name>.md",
    "workplan": "tasks.md or workplan.md",
}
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
:root {
  --paper: #f3ecdf; --sheet: #fffdf8; --sheet-soft: #faf4e9; --ink: #202925;
  --muted: #53615a; --line: #d6cab5; --line-strong: #b9a98e; --teal: #0d6661;
  --teal-deep: #084945; --teal-wash: #e3efec; --focus: #0a6b66;
  --connector: #8ba8a2;
  --proposed: #28577d; --proposed-bg: #e8f0f8; --verified: #23613d;
  --verified-bg: #e6f1e8; --pending: #755200; --pending-bg: #fbf1d5;
  --rejected: #8a2d2d; --rejected-bg: #f8e6e3; --declared: #4d5651;
  --declared-bg: #eef0ec;
  --sans: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  --serif: "Iowan Old Style", "Palatino Linotype", "Book Antiqua", Palatino, Georgia, serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
*, *::before, *::after { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; scroll-behavior: smooth; }
body { margin: 0; font-family: var(--sans); color: var(--ink); background: var(--paper); line-height: 1.58; overflow-wrap: anywhere; }
h1, h2, h3 { font-family: var(--serif); }
a { color: var(--teal-deep); text-decoration-thickness: .07em; text-underline-offset: .18em; }
a:hover { color: #053a37; }
a:focus-visible, summary:focus-visible { outline: 3px solid var(--focus); outline-offset: 3px; border-radius: .25rem; }
.skip { position: absolute; left: -9999px; top: 0; background: var(--sheet); color: var(--ink); padding: .5rem .75rem; border: 2px solid var(--teal); border-radius: .35rem; }
.skip:focus { left: 1rem; top: 1rem; z-index: 20; }
.wrap { width: 100%; max-width: 1280px; margin: 0 auto; padding: .9rem 1.1rem 1.5rem; }
header.page-header { background: transparent; border: 0; border-bottom: 2px solid var(--line-strong); border-radius: 0; padding: .15rem 0 .85rem; margin: 0 0 .9rem; }
.eyebrow { margin: 0 0 .25rem; font-family: var(--sans); font-size: .74rem; letter-spacing: .12em; text-transform: uppercase; color: var(--teal); font-weight: 700; }
h1 { margin: .08rem 0 .35rem; font-size: clamp(1.7rem, 4vw, 2.55rem); line-height: 1.1; letter-spacing: -.015em; font-weight: 700; }
h2 { font-size: clamp(1.2rem, 2.6vw, 1.5rem); line-height: 1.22; margin: 0 0 .55rem; color: var(--teal-deep); }
h2:first-child, h3:first-child { margin-top: 0; }
h3 { font-size: 1.06rem; line-height: 1.3; margin: 1rem 0 .35rem; }
h4 { font-family: var(--sans); font-size: .92rem; margin: .8rem 0 .25rem; }
.meta, .doc-map, .legend, .diagram-edges, .trace-head, .md-outline-list, .outs, .quick-guide { display: flex; flex-wrap: wrap; }
.series-path { margin: .65rem 0 0; padding-top: .55rem; border-top: 1px solid var(--line); }
.series-label, .toc-title { margin: 0 0 .3rem; font-family: var(--sans); font-size: .68rem; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; color: var(--muted); }
.doc-path { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .45rem; }
.doc-step { min-width: 0; position: relative; }
.doc-step:not(:last-child)::after { content: ""; position: absolute; right: -.45rem; top: 50%; width: .45rem; border-top: 2px solid var(--line-strong); }
.doc-step > a, .doc-step > span { display: flex; align-items: flex-start; gap: .38rem; min-height: 2.75rem; padding: .36rem .4rem; border: 1px solid var(--line); border-radius: .5rem; background: var(--sheet); text-decoration: none; color: var(--ink); }
.doc-step > a:hover { border-color: var(--teal); background: var(--teal-wash); }
.doc-step.is-current > span { border-color: var(--teal); border-top: 3px solid var(--teal); background: var(--teal-wash); color: var(--teal-deep); font-weight: 700; }
.doc-num { flex: none; display: inline-grid; place-items: center; width: 1.45rem; height: 1.45rem; border-radius: 50%; background: var(--teal); color: #fff; font-family: var(--sans); font-size: .74rem; font-weight: 700; }
.doc-step.is-current > span .doc-num { background: var(--teal-deep); }
.doc-text { display: flex; flex-direction: column; min-width: 0; line-height: 1.25; }
.doc-role { font-family: var(--sans); font-size: .78rem; font-weight: 700; }
.doc-stage { font-family: var(--sans); color: var(--muted); font-size: .71rem; }
.mobile-toc { display: none; margin: 0 0 .75rem; background: var(--sheet-soft); border: 1px solid var(--line); border-radius: .55rem; padding: .25rem .6rem; }
.mobile-toc-links { list-style: none; margin: .1rem 0 .4rem; padding: 0; display: flex; flex-wrap: wrap; gap: .35rem .45rem; }
.mobile-toc-links a { display: inline-flex; align-items: center; min-height: 2.75rem; padding: .4rem .6rem; border: 1px solid var(--line); border-radius: 999px; background: var(--sheet); text-decoration: none; font-size: .82rem; }
.layout { display: grid; grid-template-columns: minmax(12.5rem, 15rem) minmax(0, 1fr); grid-template-areas: "sidebar main"; gap: 1.35rem; align-items: start; }
.sidebar { grid-area: sidebar; position: sticky; top: 1rem; max-height: calc(100vh - 2rem); overflow: auto; }
.toc-nav { background: var(--sheet-soft); border: 1px solid var(--line); border-radius: .7rem; padding: .75rem .65rem; font-family: var(--sans); }
.toc-list { list-style: none; margin: 0; padding: 0; display: grid; gap: .08rem; }
.toc-list a { display: block; padding: .38rem .45rem; min-height: 2.75rem; border-radius: .35rem; color: var(--ink); text-decoration: none; font-size: .84rem; line-height: 1.3; }
.toc-list a:hover { background: var(--teal-wash); color: var(--teal-deep); }
.toc-sub { margin-top: .25rem; border-top: 1px solid var(--line); padding-top: .25rem; }
.toc-sub a { padding-left: .9rem; font-size: .78rem; color: var(--muted); }
main { grid-area: main; min-width: 0; }
section { background: transparent; border: 0; border-radius: 0; padding: 0; margin: 0 0 1.5rem; scroll-margin-top: 1rem; }
nav#mapa { background: var(--sheet-soft); border: 1px solid var(--line); border-radius: .65rem; padding: .75rem .9rem; margin: 0 0 1.25rem; }
section:target, .step:target, .trace-item:target, .md-section:target, .diagram-source:target { outline: 3px solid var(--teal-wash); outline-offset: 3px; }
[id] { scroll-margin-top: 1rem; }
.summary { font-family: var(--serif); font-size: 1.15rem; line-height: 1.48; margin: .3rem 0 .75rem; }
.lead-excerpt { margin: .3rem 0 .85rem; }
.lead-text { font-family: var(--serif); font-size: 1.13rem; line-height: 1.5; margin: .1rem 0 0; }
.quick-guide { align-items: baseline; gap: .2rem .7rem; margin: .7rem 0 0; padding-top: .55rem; border-top: 1px solid var(--line); color: var(--muted); font-size: .83rem; }
.quick-label { font-family: var(--sans); font-weight: 700; font-size: .68rem; letter-spacing: .08em; text-transform: uppercase; color: var(--teal); margin-right: .25rem; }
.decisions { margin: .3rem 0 .5rem; padding-left: 1.2rem; }
.decisions li { margin: .2rem 0; }
.diagnostics { margin: .65rem 0 .55rem; background: var(--sheet-soft); border: 1px solid var(--line); border-radius: .55rem; padding: .3rem .6rem; font-family: var(--sans); }
.diagnostics-body p { margin: .35rem 0; font-size: .85rem; }
.diagnostics .pending { margin: .3rem 0; }
.pending { color: var(--pending); background: var(--pending-bg); border-left: 3px solid var(--pending); padding: .38rem .6rem; border-radius: .3rem; margin: .4rem 0; }
.hint, .detail, .muted { color: var(--muted); font-size: .88rem; }
.hint { margin: .3rem 0 .6rem; }
.approval { margin: .55rem 0 0; }
.doc-map { list-style: none; padding: 0; margin: .25rem 0 .55rem; gap: .3rem .45rem; }
.doc-map a { display: inline-block; padding: .32rem .58rem; min-height: 2.75rem; border: 1px solid var(--line); border-radius: 999px; background: var(--sheet); text-decoration: none; font-size: .84rem; }
.doc-map a:hover { border-color: var(--teal); background: var(--teal-wash); }
.flow-map { columns: 2 220px; padding-left: 1.25rem; margin: .25rem 0 0; }
.flow-map li { break-inside: avoid; margin: .18rem 0; }
.flow-map a { display: inline-block; padding: .16rem 0; }
.legend { list-style: none; padding: 0; margin: .4rem 0 .75rem; gap: .3rem .8rem; font-size: .78rem; font-family: var(--sans); }
.legend li { display: flex; align-items: center; gap: .32rem; }
.swatch { display: inline-block; width: 1.6rem; height: 0; border-top: 3px solid var(--teal); }
.swatch.edge-exception { border-top-style: dashed; border-color: var(--rejected); }
.swatch.edge-block { border-top-style: dotted; border-color: #7c3f12; }
.swatch.edge-wait { border-top-style: dashed; border-color: #6b3e8f; }
.swatch.edge-parallel { border-top-style: double; border-color: var(--teal); }
.swatch.edge-recovery { border-top-style: dashed; border-color: #4c6b24; }
.flow-diagram { display: grid; gap: .75rem; }
.diagram-source, .trace-item { border: 1px solid var(--line); border-radius: .7rem; padding: .65rem .75rem; background: var(--sheet-soft); min-width: 0; }
.diagram-source { border-left: 3px solid var(--teal); display: grid; grid-template-columns: minmax(8rem, .8fr) minmax(0, 1.6fr); column-gap: 1.35rem; align-items: center; }
.diagram-node { display: flex; align-items: center; gap: .4rem; min-height: 2.5rem; padding: .38rem .5rem; border: 1px solid var(--line); border-radius: .5rem; background: var(--sheet); color: var(--teal-deep); font-weight: 700; text-decoration: none; }
.diagram-node:hover { border-color: var(--teal); background: var(--teal-wash); }
.diagram-edges { position: relative; list-style: none; margin: 0; padding: 0; display: grid; gap: .55rem; min-width: 0; align-items: stretch; }
.diagram-edges::before { content: ""; position: absolute; left: -1.35rem; top: 50%; width: 1.35rem; border-top: 2px solid var(--connector); }
.diagram-branch { position: relative; padding-left: 1.15rem; min-width: 0; }
.diagram-branch::before { content: ""; position: absolute; left: 0; top: 50%; width: 1.15rem; border-top: 2px solid var(--connector); }
.diagram-branch::after { content: ""; position: absolute; left: 0; top: -.275rem; bottom: -.275rem; border-left: 2px solid var(--connector); }
.diagram-branch:first-child::after { top: 50%; }
.diagram-branch:last-child::after { bottom: 50%; }
.diagram-branch:only-child::after { display: none; }
.diagram-edge { display: flex; flex-wrap: wrap; align-items: center; gap: .35rem .65rem; border: 1px solid var(--line); border-radius: .55rem; padding: .4rem .55rem; min-height: 2.75rem; background: var(--sheet); font-size: .84rem; max-width: 100%; text-decoration: none; color: var(--ink); }
.diagram-edge:hover { border-color: var(--teal); background: var(--teal-wash); }
.branch-label { display: flex; flex-wrap: wrap; align-items: center; gap: .32rem .55rem; flex: 1 1 10rem; min-width: 0; }
.branch-end { display: inline-flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: .32rem; max-width: 100%; flex: none; }
.arrow-target { display: inline-flex; align-items: center; gap: .32rem; max-width: 100%; min-width: 0; }
.target-caption { font-family: var(--sans); font-size: .7rem; color: var(--muted); white-space: nowrap; }
.edge-normal { --edge-color: #1e5d59; }
.edge-exception { --edge-color: #8a2d2d; }
.edge-block { --edge-color: #7c3f12; }
.edge-wait { --edge-color: #6b3e8f; }
.edge-parallel { --edge-color: #0d6661; }
.edge-recovery { --edge-color: #4c6b24; }
.edge-arrow { width: 1.6rem; height: .8rem; flex: none; color: var(--edge-color, var(--teal)); }
.edge-arrow path { fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.edge-exception .edge-arrow path { stroke-dasharray: 4 2; }
.edge-block .edge-arrow path { stroke-dasharray: 1 3; }
.edge-wait .edge-arrow path { stroke-dasharray: 6 2; }
.edge-parallel .edge-arrow path { stroke-dasharray: 7 2 1 2; }
.edge-recovery .edge-arrow path { stroke-dasharray: 3 2; }
.edge-label { font-family: var(--sans); font-size: .71rem; font-weight: 700; padding: .04rem .38rem; border: 1px solid currentColor; border-radius: 999px; color: var(--edge-color, var(--teal-deep)); }
.edge-condition { font-family: var(--sans); font-weight: 600; color: var(--ink); }
.diagram-target { font-family: var(--sans); font-weight: 700; padding: .06rem .4rem; border: 1px solid var(--edge-color, var(--teal)); border-radius: .35rem; background: var(--sheet); color: var(--ink); min-width: 0; overflow-wrap: break-word; white-space: normal; }
.step { border: 1px solid var(--line); border-left: 4px solid var(--teal); border-radius: .7rem; padding: .8rem .95rem; margin: .8rem 0; background: var(--sheet); }
.backlink { margin: .2rem 0 .45rem; font-size: .82rem; display: flex; flex-wrap: wrap; gap: .25rem .85rem; }
.backlink a { padding: .22rem 0; }
.badge { display: inline-block; border: 1px solid transparent; border-radius: 999px; padding: .06rem .5rem; font-family: var(--sans); font-size: .74rem; font-weight: 700; white-space: normal; }
.badge.propuesto { background: var(--proposed-bg); color: var(--proposed); border-color: #8eb1cf; }
.badge.verificado { background: var(--verified-bg); color: var(--verified); border-color: #7eb48e; }
.badge.pendiente { background: var(--pending-bg); color: var(--pending); border-color: #d1ac55; }
.badge.declarado { background: var(--declared-bg); color: var(--declared); border-color: #a9b4ad; }
.badge.rechazado { background: var(--rejected-bg); color: var(--rejected); border-color: #d59b94; }
dl.step-facts { display: grid; grid-template-columns: minmax(5.5rem, 8rem) minmax(0, 1fr); gap: .25rem .75rem; margin: .5rem 0; }
dl.step-facts dt { font-family: var(--sans); font-size: .84rem; font-weight: 700; }
dl.step-facts dd { margin: 0; min-width: 0; }
dl.step-facts ul { margin: 0; padding-left: 1.1rem; }
.outs { list-style: none; padding: 0; margin: .3rem 0 0; gap: .3rem .5rem; }
.outs li { display: flex; flex-wrap: wrap; align-items: center; gap: .32rem; }
.edge-chip { font-size: .74rem; font-weight: 700; padding: .04rem .4rem; border-radius: .35rem; border: 1px solid currentColor; font-family: var(--sans); }
.edge-chip.edge-normal { color: #1e5d59; }
.edge-chip.edge-exception { color: #8a2d2d; }
.edge-chip.edge-block { color: #7c3f12; }
.edge-chip.edge-wait { color: #6b3e8f; }
.edge-chip.edge-parallel { color: var(--teal); }
.edge-chip.edge-recovery { color: #4c6b24; }
.edge-note { color: var(--muted); font-size: .86rem; }
details { border: 1px solid var(--line); border-radius: .55rem; padding: .35rem .65rem; margin: .5rem 0; background: var(--sheet); }
summary { cursor: pointer; font-weight: 600; min-height: 2.75rem; display: flex; align-items: center; gap: .45rem; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary::before { content: "▸"; flex: none; color: var(--teal); font-family: var(--sans); font-size: .9rem; transition: transform .15s ease; }
details[open] > summary::before { transform: rotate(90deg); }
details > summary + * { margin-top: .25rem; }
pre { margin: .45rem 0 0; padding: .65rem .7rem; background: #f7f1e5; border: 1px solid var(--line); border-radius: .5rem; max-width: 100%; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; font-family: var(--mono); font-size: .8rem; line-height: 1.5; }
code { font-family: var(--mono); font-size: .9em; }
.source-list { padding-left: 1.2rem; }
.trace-list { display: grid; gap: .5rem; }
.trace-item { border-radius: .55rem; padding: .5rem .65rem; background: var(--sheet); }
.trace-head { align-items: center; gap: .3rem .45rem; }
.trace-head > strong { font-family: var(--sans); font-size: .84rem; color: var(--teal-deep); }
.trace-text { flex: 1 1 14rem; min-width: 0; }
.trace-links { margin: .35rem 0 0; padding-left: 1.15rem; }
.trace-links li { margin: .12rem 0; }
.missing-ref { color: var(--rejected); }
.reading-head, .outline-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: .3rem .8rem; }
.md-outline { background: var(--sheet-soft); border: 1px solid var(--line); border-radius: .6rem; padding: .6rem .75rem; margin: .55rem 0 .8rem; }
.md-outline-list { margin: 0; padding-left: 1.2rem; gap: .35rem .9rem; }
.outline-item { flex: 1 1 16rem; min-width: 0; margin: .12rem 0; }
.outline-l3, .outline-l4, .outline-l5, .outline-l6 { margin-left: .6rem; font-size: .93rem; }
.outline-excerpt { color: var(--muted); font-size: .84rem; }
.outline-more { color: var(--muted); font-size: .84rem; flex-basis: 100%; }
.md-sections { display: grid; grid-template-columns: minmax(0, 1fr); gap: .5rem; }
.md-section { scroll-margin-top: 1rem; }
.md-heading { margin: .65rem 0 .25rem; color: var(--ink); }
.md-back { margin: .1rem 0 .3rem; font-family: var(--sans); font-size: .74rem; }
.md-content { margin: .2rem 0 .45rem; background: var(--sheet-soft); }
.md-prose > :first-child { margin-top: .15rem; }
.md-prose p { margin: .45rem 0; }
.md-prose ul, .md-prose ol { padding-left: 1.3rem; }
.md-prose li { margin: .18rem 0; }
.md-prose blockquote { margin: .5rem 0; padding: .4rem .7rem; border-left: 3px solid var(--teal); background: var(--teal-wash); color: #233a37; }
.md-code-block { background: var(--sheet); }
.md-table-wrap { max-width: 100%; overflow-x: auto; margin: .5rem 0; border: 1px solid var(--line); border-radius: .5rem; }
table { border-collapse: collapse; width: 100%; font-size: .88rem; }
th, td { text-align: left; padding: .42rem .52rem; border-bottom: 1px solid var(--line); vertical-align: top; overflow-wrap: break-word; word-break: normal; }
th { background: var(--teal-wash); color: var(--teal-deep); font-family: var(--sans); font-size: .78rem; }
tr:last-child td { border-bottom: 0; }
.md-link { font-weight: 600; }
.md-url { color: var(--muted); font-size: .86em; overflow-wrap: break-word; }
.pager { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .5rem; margin: 0 0 1rem; }
.pager-link { display: inline-flex; align-items: center; min-height: 2.75rem; padding: .4rem .7rem; border: 1px solid var(--line); border-radius: .5rem; background: var(--sheet); text-decoration: none; font-weight: 600; font-size: .88rem; }
.pager-link:hover { border-color: var(--teal); background: var(--teal-wash); }
footer { background: transparent; border: 0; border-top: 1px solid var(--line); border-radius: 0; padding: .8rem 0 0; margin: 1rem 0 0; font-size: .82rem; color: var(--muted); }
@media (max-width: 979px) {
  .layout { grid-template-columns: minmax(0, 1fr); grid-template-areas: "main"; }
  .sidebar { display: none; }
  .mobile-toc { display: block; }
}
@media (max-width: 720px) {
  .diagram-source { display: block; }
  .diagram-node { position: relative; display: flex; width: 100%; padding-left: 1.6rem; }
  .diagram-node::before { content: ""; position: absolute; left: .5rem; top: .55rem; width: .5rem; height: .5rem; border-radius: 50%; background: var(--teal); }
  .diagram-node::after { content: ""; position: absolute; left: .75rem; top: 1rem; bottom: -.55rem; border-left: 2px solid var(--connector); }
  .diagram-edges { margin-top: .55rem; padding-left: 0; }
  .diagram-edges::before { display: none; }
  .diagram-branch { padding-left: 1.6rem; }
  .diagram-branch::before { left: .75rem; width: .85rem; }
  .diagram-branch::after { left: .75rem; top: -.275rem; bottom: -.275rem; }
  .diagram-branch:first-child::after { top: 0; }
  .diagram-branch:last-child::after { bottom: 50%; }
  .diagram-branch:only-child::after { display: block; top: 0; bottom: 50%; }
  .branch-end { margin-left: auto; }
}
@media (max-width: 640px) {
  .wrap { padding: .6rem .7rem 1rem; }
  header.page-header { padding-bottom: .65rem; margin-bottom: .7rem; }
  .doc-path { gap: .3rem; }
  .doc-step:not(:last-child)::after { right: -.3rem; width: .3rem; }
  .doc-step > a, .doc-step > span { padding: .32rem .3rem; gap: .28rem; height: 100%; }
  .doc-num { width: 1.25rem; height: 1.25rem; font-size: .68rem; }
  .doc-role { font-size: .78rem; }
  .doc-stage { font-size: .72rem; }
  .series-label { margin-bottom: .25rem; }
  dl.step-facts { grid-template-columns: minmax(0, 1fr); }
  dl.step-facts dt { margin-top: .25rem; }
  .flow-map { columns: 1; }
  .md-table-wrap { overflow-x: visible; border: 0; border-radius: 0; background: transparent; }
  .md-table-wrap table, .md-table-wrap thead, .md-table-wrap tbody, .md-table-wrap tr, .md-table-wrap th, .md-table-wrap td { display: block; width: 100%; }
  .md-table-wrap thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  .md-table-wrap tr { border: 1px solid var(--line); border-radius: .5rem; background: var(--sheet); margin: 0 0 .5rem; padding: .2rem .55rem; }
  .md-table-wrap td { display: grid; grid-template-columns: minmax(4.5rem, 34%) minmax(0, 1fr); gap: .5rem; border: 0; border-bottom: 1px solid var(--line); padding: .42rem 0; overflow-wrap: break-word; word-break: normal; }
  .md-table-wrap td > span { min-width: 0; overflow-wrap: anywhere; }
  .md-table-wrap td:last-child { border-bottom: 0; }
  .md-table-wrap td::before { content: attr(data-label); font-family: var(--sans); font-size: .72rem; font-weight: 700; color: var(--muted); overflow-wrap: break-word; }
  .md-table-wrap td[data-label=""] { grid-template-columns: minmax(0, 1fr); }
  .md-table-wrap td[data-label=""]::before { display: none; }
}
@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
  *, *::before, *::after { animation-duration: .01ms !important; transition-duration: .01ms !important; }
}
@media print {
  body { background: #fff; color: #111; }
  .wrap { max-width: none; padding: 0; }
  .sidebar, .mobile-toc, .skip, .pager, .series-path { display: none; }
  header.page-header { border-color: #bbb; }
  nav#mapa { border-color: #bbb; }
  a { color: inherit; }
  details { break-inside: avoid; }
  h2, h3, h4 { break-after: avoid; }
}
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


def _normalize_path(arg: str) -> Path:
    path = Path(os.path.expanduser(arg))
    return path if path.is_absolute() else Path.cwd() / path


def _read_source(source_arg: str) -> tuple[Path, str, int]:
    if not source_arg:
        raise PlanHtmlError("SOURCE.md is required")
    if "\x00" in source_arg:
        raise PlanHtmlError("SOURCE path contains a NUL byte")
    source_path = _normalize_path(source_arg)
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


def _validate_include_arg(rel: str) -> Path:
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
    if not candidate.parts:
        raise PlanHtmlError("--include must be a relative .md path")
    if candidate.suffix.lower() != ".md":
        raise PlanHtmlError(f"--include must be a .md file: {rel}")
    return candidate


def _resolve_include(rel: str, base_dir: Path) -> tuple[Path, str]:
    candidate = _validate_include_arg(rel)
    parts = candidate.parts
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


def _digest(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def _verify_publish_target(
    out_path: Path, source_name: str | None, expected_digest: bytes | None
) -> None:
    if not source_name or expected_digest is None:
        raise PlanHtmlError(
            f"Refusing to overwrite {out_path}: expected output version is required"
        )
    current = _existing_output(out_path, source_name)
    if current is None:
        raise PlanHtmlError(
            f"Refusing to overwrite {out_path}: destination disappeared before publish"
        )
    if _digest(current) != expected_digest:
        raise PlanHtmlError(
            f"Refusing to overwrite {out_path}: output changed before publish"
        )


def _atomic_write(
    out_path: Path,
    data: bytes,
    *,
    replace: bool,
    source_name: str | None = None,
    expected_digest: bytes | None = None,
) -> None:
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
            _verify_publish_target(out_path, source_name, expected_digest)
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
    return EDGE_LABELS[edge["tipo"]]


def _edge_condition(edge: dict) -> str:
    value = edge.get("etiqueta")
    return value.strip() if isinstance(value, str) else ""


def _role_key_from_name(filename: str) -> str | None:
    stem = Path(filename).stem.lower()
    for role_key, stems in ROLE_FILES.items():
        if stem in stems:
            return role_key
    if stem.startswith("spec-") and len(stem) > len("spec-"):
        return "spec"
    return None


def _role_key_for_path(source_path: Path, role_key: str | None = None) -> str:
    if role_key in ROLE_INFO:
        return role_key
    return _role_key_from_name(source_path.name) or "plan"


def _quick_guide_html(role_key: str) -> str:
    info = ROLE_INFO[role_key]
    return (
        '<p class="quick-guide" aria-label="Pregunta guía">'
        f'<span class="quick-label">Pregunta guía · {esc(info["stage"])}</span>'
        f'<span>{esc(info["question"])}</span>'
        '<span class="quick-label">Qué encontrarás</span>'
        f'<span>{esc(info["outcome"])}</span></p>'
    )


def _approval_html(contract: dict | None) -> str:
    cls, label, detail = contract["aprobacion"] if contract else ("pendiente", "Pendiente", "No declarada por el autor.")
    detail_html = f' <span class="detail">{esc(detail)}</span>' if detail else ""
    return (
        f'<p class="approval"><strong>Aprobación:</strong> '
        f'<span class="badge {cls}">{esc(label)}</span>{detail_html}</p>'
    )


def _lead_html(lead: str) -> str:
    return (
        '<div class="lead-excerpt" aria-label="Extracto del documento">'
        '<p class="eyebrow">Extracto del documento</p>'
        f'<p class="lead-text">{esc(lead)}</p></div>'
    )


def _contract_diagnostics(contract: dict | None) -> str:
    present = contract is not None
    version = contract["version"] if contract and contract["version"] else None
    version_html = esc(version) if version else '<span class="badge pendiente">No declarada</span>'
    missing: list[str] = []
    if contract is None:
        missing.append(
            "Pendiente: sin resumen declarado. Pendiente: sin decisiones pendientes declaradas."
        )
        missing.append("Pendiente: sin alcance declarado. Pendiente: sin límites declarados.")
        missing.append(
            "Sin flujo declarado. Pendiente: no hay pasos en un bloque pm-flow; no se infiere "
            "ningún flujo. Pendiente: sin trazabilidad declarada. No hay requisitos, escenarios, "
            "tareas ni pruebas en un bloque pm-flow."
        )
    else:
        fields = []
        if not (contract["resumen"] and contract["resumen"].strip()):
            fields.append("Pendiente: sin resumen declarado.")
        if not contract["decisiones_pendientes"]:
            fields.append("Pendiente: sin decisiones pendientes declaradas.")
        if not (contract["alcance"] and contract["alcance"].strip()):
            fields.append("Pendiente: sin alcance declarado.")
        if not contract["limites"]:
            fields.append("Pendiente: sin límites declarados.")
        if not contract["pasos"]:
            fields.append(
                "Sin flujo declarado. Pendiente: no hay pasos en un bloque pm-flow; "
                "no se infiere ningún flujo."
            )
        trace = contract["trazabilidad"]
        if trace is None or not any(trace[category] for category in TRACE_FIELDS):
            fields.append(
                "Pendiente: sin trazabilidad declarada. No hay requisitos, escenarios, tareas "
                "ni pruebas en un bloque pm-flow."
            )
        if fields:
            missing.append(" ".join(fields))
    missing_html = "".join(f'<p class="pending">{esc(item)}</p>' for item in missing)
    if present and not missing_html:
        missing_html = '<p class="hint">Sin campos faltantes declarados.</p>'
    return (
        '<details class="diagnostics">'
        f'<summary>Ficha del documento{f" · Versión: {version_html}" if version else ""}</summary>'
        '<div class="diagnostics-body">'
        f'<p>Contrato pm-flow: {"presente" if present else "ausente"}</p>'
        f'<p>Versión: {version_html}</p>'
        f'{missing_html}</div></details>'
    )


def _page_presence(contract: dict | None) -> dict:
    if contract is None:
        return {"present": False, "scope": False, "flow": False, "trace": False}
    trace = contract["trazabilidad"]
    return {
        "present": True,
        "scope": bool((contract["alcance"] or "").strip() or contract["limites"]),
        "flow": bool(contract["pasos"]),
        "trace": trace is not None and any(trace[category] for category in TRACE_FIELDS),
    }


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
            kind = edge["tipo"]
            target = edge["to"]
            condition = _edge_condition(edge)
            condition_html = (
                f'<span class="edge-condition">{esc(condition)}</span>' if condition else ""
            )
            edges.append(
                f'<li class="diagram-branch"><a class="diagram-edge edge-{kind}" '
                f'href="#paso-{esc(target)}" data-tipo="{kind}">'
                f'<span class="branch-label">{condition_html}'
                f'<span class="edge-label">{esc(EDGE_LABELS[kind])}</span></span>'
                f'<span class="branch-end"><span class="target-caption">Ir al paso</span>'
                f'<span class="arrow-target">{ARROW_SVG}'
                f'<span class="diagram-target">{esc(target)}</span></span></span></a></li>'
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
    hint = (
        "Cada rama sale del paso de origen y se conecta con su destino; la condición escrita por "
        "el autor y el tipo de conexión se muestran por separado."
    )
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
            kind = edge["tipo"]
            target = edge["to"]
            condition = _edge_condition(edge)
            note = f' <span class="edge-note">— {esc(condition)}</span>' if condition else ""
            outs.append(
                f'<li><span class="edge-chip edge-{kind}">{esc(EDGE_LABELS[kind])}</span> '
                f'<a href="#paso-{esc(target)}">{esc(target)}</a>{note}</li>'
            )
        outputs = f'<ul class="outs">{"".join(outs)}</ul>'
    else:
        outputs = '<p class="pending">Pendiente: sin conexiones declaradas.</p>'
    return (
        f'<article class="step" id="paso-{esc(sid)}">\n'
        f'<h3>{esc(sid)} — {esc(title)}</h3>\n'
        '<p class="backlink"><a href="#mapa">Volver al mapa</a>'
        f'<a href="#diagrama-paso-{esc(sid)}">Ver en el diagrama</a></p>\n'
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
    parts.append(
        '<p class="hint">Enlaces directos declarados por el autor; lo que falta se marca como '
        '<strong>Pendiente</strong> y no se infiere entre variantes.</p>'
    )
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
        f'<li><code>{esc(label)}</code> — {"principal" if index == 0 else "incluida"}</li>'
        for index, (label, _) in enumerate(sources)
    )
    blocks = []
    for index, (label, text) in enumerate(sources):
        blocks.append(
            f'<details class="source" id="fuente-{index + 1}">'
            f'<summary>Markdown original — {esc(label)}</summary>'
            f'<pre><code>{esc(text)}</code></pre></details>'
        )
    return (
        '<section id="fuentes" aria-labelledby="fuentes-titulo">'
        '<div class="reading-head"><p class="eyebrow">Fuente exacta</p>'
        '<h2 id="fuentes-titulo">Fuentes</h2></div>'
        '<p class="hint">Solo se incluyen la fuente principal y las fuentes declaradas explícitamente; '
        'cada bloque conserva el Markdown original escapado, con sus finales de línea.</p>'
        f'<ul class="source-list">{listing}</ul>{"".join(blocks)}</section>'
    )


def _toc_items(contract: dict | None) -> list[tuple[str, str]]:
    presence = _page_presence(contract)
    items = [("#resumen", "Vista rápida")]
    if presence["present"]:
        if presence["scope"]:
            items.append(("#alcance", "Alcance y límites"))
        items.append(("#mapa", "Mapa"))
        if presence["flow"]:
            items.append(("#flujo", "Flujo"))
        if presence["trace"]:
            items.append(("#trazabilidad", "Trazabilidad"))
        items.append(("#lectura", "Lectura del documento"))
    else:
        items.append(("#lectura", "Lectura del documento"))
        items.append(("#mapa", "Mapa"))
    items.append(("#fuentes", "Fuentes exactas"))
    return items


def _render_map(contract: dict | None) -> str:
    doc_items = [(href, label) for href, label in _toc_items(contract) if href != "#mapa"]
    doc_list = "".join(f'<li><a href="{href}">{esc(label)}</a></li>' for href, label in doc_items)
    parts = ['<nav id="mapa" aria-label="Mapa del documento">', '<h2 id="mapa-titulo">Mapa</h2>',
             f'<ul class="doc-map">{doc_list}</ul>']
    steps = contract["pasos"] if contract else []
    if steps:
        flow_items = "".join(
            f'<li><a href="#paso-{esc(step["id"])}">{esc(step["id"])} — '
            f'{esc(step["titulo"] or "(sin título declarado)")}</a></li>'
            for step in steps
        )
        parts.append(f'<h3>Pasos del flujo</h3><ol class="flow-map">{flow_items}</ol>')
    parts.append("</nav>")
    return "\n".join(parts)


def _render_summary(contract: dict | None, role_key: str, lead: str | None = None) -> str:
    parts = [
        '<section id="resumen" aria-labelledby="resumen-titulo">',
        '<p class="eyebrow">Vista rápida</p>',
        '<h2 id="resumen-titulo">Resumen</h2>',
    ]
    if contract is not None:
        resumen = contract["resumen"]
        if resumen and resumen.strip():
            parts.append(f'<p class="summary">{esc(resumen)}</p>')
        elif lead:
            parts.append(_lead_html(lead))
        decisions = contract["decisiones_pendientes"]
        if decisions:
            decisions_html = "".join(f"<li>{esc(item)}</li>" for item in decisions)
            parts.append(f'<h3>Decisiones pendientes</h3><ul class="decisions">{decisions_html}</ul>')
    elif lead:
        parts.append(_lead_html(lead))
    parts.append(_contract_diagnostics(contract))
    parts.append(_approval_html(contract))
    parts.append(_quick_guide_html(role_key))
    parts.append("</section>")
    return "\n".join(parts)


def _render_scope(contract: dict | None) -> str:
    parts = []
    if contract and contract["alcance"] and contract["alcance"].strip():
        parts.append(f'<h3>Alcance</h3><p>{esc(contract["alcance"])}</p>')
    limits = contract["limites"] if contract else []
    if limits:
        parts.append(
            '<h3>Límites</h3><ul>' + "".join(f"<li>{esc(item)}</li>" for item in limits) + "</ul>"
        )
    if not parts:
        return ""
    return (
        '<section id="alcance" aria-labelledby="alcance-titulo">'
        '<h2 id="alcance-titulo">Alcance y límites</h2>'
        + "".join(parts) + "</section>"
    )


def _render_reading(text: str) -> str:
    reading = render_markdown_reading(text)
    return (
        '<section id="lectura" aria-labelledby="lectura-titulo">'
        '<div class="reading-head"><div><p class="eyebrow">Texto del documento</p>'
        '<h2 id="lectura-titulo">Lectura guiada</h2></div></div>'
        '<p class="hint">Vista legible por títulos del Markdown principal. El texto original exacto '
        'también está en <a href="#fuentes">Fuentes</a>.</p>'
        '<nav class="md-outline" id="lectura-indice" aria-label="Índice del documento">'
        f'{reading["outline"]}</nav>'
        f'<div class="md-sections">{reading["body"]}</div>'
        '</section>'
    )


def _render_toc(contract: dict | None) -> str:
    items = _toc_items(contract)
    links = "".join(
        f'<li><a href="{href}">{esc(label)}</a></li>' for href, label in items
    )
    steps = contract["pasos"] if contract and _page_presence(contract)["flow"] else []
    sub = ""
    if steps:
        sub_links = "".join(
            f'<li><a href="#paso-{esc(step["id"])}">{esc(step["id"])} — '
            f'{esc(step["titulo"] or "(sin título declarado)")}</a></li>'
            for step in steps
        )
        sub = f'<ul class="toc-list toc-sub" aria-label="Pasos">{sub_links}</ul>'
    return (
        '<aside class="sidebar" aria-label="Índice lateral">'
        '<nav class="toc-nav" id="indice" aria-label="Índice de la página">'
        '<p class="toc-title">En esta página</p>'
        f'<ul class="toc-list">{links}</ul>{sub}</nav></aside>'
    )


def _render_mobile_toc(contract: dict | None) -> str:
    links = "".join(
        f'<li><a href="{href}">{esc(label)}</a></li>' for href, label in _toc_items(contract)
    )
    return (
        '<details class="mobile-toc">'
        '<summary>En esta página</summary>'
        f'<ul class="mobile-toc-links">{links}</ul></details>'
    )


def _render_series_path(series: dict | None, current_role: str) -> str:
    if not series:
        return ""
    items = []
    for index, page in enumerate(series["pages"], 1):
        role_key = page["role"]
        href = quote(page["out_name"], safe="")
        content = (
            f'<span class="doc-num">{index}</span>'
            '<span class="doc-text">'
            f'<span class="doc-role">{esc(SERIES_SHORT_ROLES[role_key])}</span>'
            f'<span class="doc-stage">{esc(SERIES_STAGES[role_key])}</span></span>'
        )
        if role_key == current_role:
            items.append(
                f'<li class="doc-step is-current"><span aria-current="page">{content}</span></li>'
            )
        else:
            items.append(f'<li class="doc-step"><a href="{href}">{content}</a></li>')
    return (
        '<nav class="series-path" aria-label="Ruta del plan">'
        '<p class="series-label">Ruta del plan</p>'
        f'<ol class="doc-path">{"".join(items)}</ol></nav>'
    )


def _render_pager(series: dict | None, current_role: str) -> str:
    if not series:
        return ""
    pages = series["pages"]
    index = next(
        (i for i, page in enumerate(pages) if page["role"] == current_role), None
    )
    if index is None:
        return ""
    links = []
    if index > 0:
        previous = pages[index - 1]
        info = ROLE_INFO[previous["role"]]
        links.append(
            f'<a class="pager-link pager-prev" href="{quote(previous["out_name"], safe="")}">'
            f'← Anterior: {esc(info["label"])} · {esc(SERIES_STAGES[previous["role"]])}</a>'
        )
    if index + 1 < len(pages):
        following = pages[index + 1]
        info = ROLE_INFO[following["role"]]
        links.append(
            f'<a class="pager-link pager-next" href="{quote(following["out_name"], safe="")}">'
            f'Siguiente: {esc(info["label"])} · {esc(SERIES_STAGES[following["role"]])} →</a>'
        )
    if not links:
        return ""
    return f'<nav class="pager" aria-label="Páginas anterior y siguiente">{"".join(links)}</nav>'


def _render_page(
    source_path: Path,
    sources: list[tuple[str, str]],
    contract: dict | None,
    *,
    series: dict | None = None,
    role_key: str | None = None,
) -> str:
    primary_text = sources[0][1]
    title = _page_title(primary_text, contract, source_path)
    role = _role_key_for_path(source_path, role_key)
    presence = _page_presence(contract)
    lead = None
    if contract is None or not (contract["resumen"] or "").strip():
        lead = extract_lead(primary_text)
    role_info = ROLE_INFO[role]
    header = (
        '<header class="page-header">'
        f'<p class="eyebrow">{esc(role_info["label"])} · {esc(role_info["stage"])}</p>'
        f'<h1>{esc(title)}</h1>'
        f'{_render_series_path(series, role)}</header>'
    )
    footer = (
        '<footer><p>Página estática generada por PM Flow con <code>pm html</code> o '
        '<code>pm html-sync</code>. No incluye JavaScript ni recursos externos; refleja solo '
        'lo declarado por el autor y no aprueba ni verifica el plan. La revisión y la aprobación quedan '
        'a cargo de la persona usuaria.</p></footer>'
    )
    main_parts = ['<main id="contenido">', _render_summary(contract, role, lead)]
    if contract is not None:
        if presence["scope"]:
            main_parts.append(_render_scope(contract))
        main_parts.append(_render_map(contract))
        if presence["flow"]:
            main_parts.append(_render_flow(contract))
        if presence["trace"]:
            main_parts.append(_render_trace(contract["trazabilidad"]))
        main_parts.append(_render_reading(primary_text))
    else:
        main_parts.append(_render_reading(primary_text))
        main_parts.append(_render_map(contract))
    main_parts.append(_render_sources(sources))
    pager = _render_pager(series, role)
    if pager:
        main_parts.append(pager)
    main_parts.append('</main>')
    main = "\n".join(main_parts)
    body = (
        '<a class="skip" href="#contenido">Saltar al contenido</a>\n'
        f'<div class="wrap">\n{header}\n{_render_mobile_toc(contract)}\n'
        f'<div class="layout">\n{_render_toc(contract)}\n{main}\n</div>\n{footer}\n</div>'
    )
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


def _series_command_hint(
    source_arg: str, series_args: tuple[str, str] | list[str], includes: list[str]
) -> str:
    args = ["pm", "html", source_arg, "--series", series_args[0], series_args[1]]
    for rel in includes:
        args.extend(["--include", rel])
    return shlex.join(args)


def _resolve_series_arg(arg: str, role_key: str, base_dir: Path | None) -> Path:
    label = ROLE_ERROR_LABELS[role_key]
    if not isinstance(arg, str) or not arg:
        raise PlanHtmlError(f"{label}: a Markdown path is required")
    if "\x00" in arg:
        raise PlanHtmlError(f"{label} path contains a NUL byte")
    if arg.startswith("~"):
        raise PlanHtmlError(f"{label} must be a path inside the PRD directory: {arg}")
    candidate = Path(arg)
    if ".." in candidate.parts:
        raise PlanHtmlError(f"{label} path must not use '..' traversal: {arg}")
    if base_dir is not None and not candidate.is_absolute() and candidate.parent == Path("."):
        candidate = base_dir / candidate
    if base_dir is not None:
        candidate_dir = os.path.abspath(os.fspath(candidate.parent if str(candidate.parent) else "."))
        base_abs = os.path.abspath(os.fspath(base_dir))
        if candidate_dir != base_abs:
            raise PlanHtmlError(f"{label} must be in the same directory as the PRD: {arg}")
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    if _role_key_from_name(candidate.name) != role_key:
        raise PlanHtmlError(f"{label} must be {ROLE_HINTS[role_key]}: {arg}")
    return candidate


def _read_series_md(
    arg: str, role_key: str, base_dir: Path | None
) -> tuple[Path, str, int]:
    path = _resolve_series_arg(arg, role_key, base_dir)
    return _read_source(str(path))


def _check_total(total: int) -> None:
    if total > MAX_TOTAL_SOURCE_BYTES:
        raise PlanHtmlError(
            f"total input Markdown is too large (limit {MAX_TOTAL_SOURCE_BYTES} bytes)"
        )


def _bounded_render_page(
    source_path: Path,
    sources: list[tuple[str, str]],
    contract: dict | None,
    *,
    series: dict | None = None,
    role_key: str | None = None,
) -> bytes:
    rendered = _render_page(
        source_path, sources, contract, series=series, role_key=role_key
    ).encode("utf-8")
    if len(rendered) > MAX_OUTPUT_BYTES:
        raise PlanHtmlError(
            f"rendered output HTML is too large (limit {MAX_OUTPUT_BYTES} bytes)"
        )
    if b"\x00" in rendered:
        raise PlanHtmlError("rendered output contains a NUL byte")
    return rendered


def _series_prepare(
    source_arg: str, series_args: list[str], includes: list[str]
) -> list[dict]:
    if not isinstance(series_args, (list, tuple)) or len(series_args) != 2:
        raise PlanHtmlError("--series requires SPEC.md and WORKPLAN.md")
    spec_arg, workplan_arg = series_args
    primary_path, primary_text, primary_size = _read_series_md(source_arg, "prd", None)
    base_dir = primary_path.parent if str(primary_path.parent) else Path(".")
    primary_stat = os.stat(primary_path)
    role_specs = [("prd", source_arg, primary_path, primary_text, primary_size)]
    seen_paths = {os.path.abspath(os.fspath(primary_path))}
    seen_idents = {(primary_stat.st_dev, primary_stat.st_ino)}
    for role_key, arg in (("spec", spec_arg), ("workplan", workplan_arg)):
        path, text, size = _read_series_md(arg, role_key, base_dir)
        abs_path = os.path.abspath(os.fspath(path))
        info = os.stat(path)
        ident = (info.st_dev, info.st_ino)
        if abs_path in seen_paths or ident in seen_idents:
            raise PlanHtmlError(f"duplicate path in --series documents: {arg}")
        seen_paths.add(abs_path)
        seen_idents.add(ident)
        role_specs.append((role_key, arg, path, text, size))
    total = sum(item[4] for item in role_specs)
    _check_total(total)
    spec_sources = [(role_specs[1][2].name, role_specs[1][3])]
    for rel in includes:
        include_path, label = _resolve_include(rel, base_dir)
        abs_include = os.path.abspath(os.fspath(include_path))
        info = os.stat(include_path)
        ident = (info.st_dev, info.st_ino)
        if abs_include in seen_paths or ident in seen_idents:
            raise PlanHtmlError(
                f"--include duplicates a --series document or another include: {rel}"
            )
        raw = _read_regular(include_path, f"--include {label}", MAX_SOURCE_BYTES)
        total += len(raw)
        _check_total(total)
        text = _decode(raw, f"--include {label}")
        seen_paths.add(abs_include)
        seen_idents.add(ident)
        spec_sources.append((label, text))

    outputs = []
    for role_key, arg, path, text, _ in role_specs:
        out_name = _output_name(path)
        outputs.append({
            "role_key": role_key,
            "arg": arg,
            "path": path,
            "text": text,
            "out_path": path.parent / out_name,
            "out_name": out_name,
        })
    if len({os.path.abspath(os.fspath(page["out_path"])) for page in outputs}) != 3:
        raise PlanHtmlError("--series documents map to colliding output pages")
    source_map = {
        "prd": [(role_specs[0][2].name, role_specs[0][3])],
        "spec": spec_sources,
        "workplan": [(role_specs[2][2].name, role_specs[2][3])],
    }
    contract_map = {
        role_key: _parse_contract(text) for role_key, _, _, text, _ in role_specs
    }
    series_ctx = {
        "pages": [
            {"role": page["role_key"], "out_name": page["out_name"]}
            for page in outputs
        ]
    }
    rendered_pages = []
    for page in outputs:
        role_key = page["role_key"]
        page["rendered"] = _bounded_render_page(
            page["path"],
            source_map[role_key],
            contract_map[role_key],
            series=series_ctx,
            role_key=role_key,
        )
        rendered_pages.append(page)
    return rendered_pages


def _series_sources_current(
    source_arg: str, series_args: list[str], includes: list[str], pages: list[dict]
) -> bool:
    try:
        fresh_pages = _series_prepare(source_arg, series_args, includes)
    except PlanHtmlError:
        return False
    if len(fresh_pages) != len(pages):
        return False
    for page, fresh in zip(pages, fresh_pages):
        if (
            page["path"] != fresh["path"]
            or page["out_path"] != fresh["out_path"]
            or page["rendered"] != fresh["rendered"]
        ):
            return False
    return True


def _run_series(
    source_arg: str, series_args: list[str], includes: list[str], check: bool
) -> int:
    pages = _series_prepare(source_arg, series_args, includes)
    hint = _series_command_hint(source_arg, series_args, includes)
    if check:
        failed = False
        errors = []
        results = []
        for page in pages:
            try:
                existing = _existing_output(page["out_path"], page["path"].name)
            except PlanHtmlError as exc:
                errors.append(exc)
                failed = True
                continue
            if existing is None:
                results.append((
                    None,
                    (
                        f"Missing: {page['out_path']} has not been generated from current "
                        f"Markdown {page['arg']}; run {hint}"
                    ),
                ))
                failed = True
            elif existing == page["rendered"]:
                results.append((page, ""))
            else:
                results.append((
                    None,
                    (
                        f"Stale: {page['out_path']} does not match current Markdown "
                        f"{page['arg']}; run {hint}"
                    ),
                ))
                failed = True
        if not failed and not _series_sources_current(
            source_arg, series_args, includes, pages
        ):
            failed = True
            results = [
                (
                    None,
                    (
                        f"Stale: {page['out_path']} does not match current Markdown "
                        f"{page['arg']}; run {hint}"
                    ),
                )
                for page in pages
            ]
        for page, message in results:
            if page is None:
                print(message)
            else:
                print(
                    f"Current: {page['out_path']} matches current Markdown {page['arg']}"
                )
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1 if failed else 0
    existing_map = {}
    for page in pages:
        existing = _existing_output(page["out_path"], page["path"].name)
        existing_map[page["role_key"]] = (
            existing is not None,
            _digest(existing) if existing is not None else None,
        )
    for page in pages:
        replace, expected_digest = existing_map[page["role_key"]]
        _atomic_write(
            page["out_path"],
            page["rendered"],
            replace=replace,
            source_name=page["path"].name,
            expected_digest=expected_digest,
        )
        print(f"Wrote {page['out_path']} (0600, self-contained Spanish HTML)")
    return 0


def _standalone_inputs_current(
    source_arg: str,
    source_path: Path,
    source_text: str,
    includes: list[str],
    include_sources: list[tuple[str, str]],
) -> bool:
    try:
        fresh_path, fresh_text, _ = _read_source(source_arg)
        if fresh_path != source_path or fresh_text != source_text:
            return False
        if len(include_sources) != len(includes):
            return False
        for rel, (label, text) in zip(includes, include_sources):
            include_path, fresh_label = _resolve_include(rel, source_path.parent)
            raw = _read_regular(include_path, f"--include {fresh_label}", MAX_SOURCE_BYTES)
            if fresh_label != label or _decode(raw, f"--include {fresh_label}") != text:
                return False
        return True
    except PlanHtmlError:
        return False


def render_command(
    source_arg: str, includes: list[str], check: bool, series: list[str] | None = None
) -> int:
    if series is not None:
        return _run_series(source_arg, list(series), includes, check)
    source_path, source_text, total = _read_source(source_arg)
    _check_total(total)
    contract = _parse_contract(source_text)
    sources = [(source_path.name, source_text)]
    for rel in includes:
        include_path, label = _resolve_include(rel, source_path.parent)
        raw = _read_regular(include_path, f"--include {label}", MAX_SOURCE_BYTES)
        total += len(raw)
        _check_total(total)
        sources.append((label, _decode(raw, f"--include {label}")))
    out_path = source_path.parent / _output_name(source_path)
    rendered = _bounded_render_page(source_path, sources, contract)
    existing = _existing_output(out_path, source_path.name)
    hint = _command_hint(source_arg, includes)
    if check:
        if existing is None:
            print(f"Missing: {out_path} has not been generated from current Markdown {source_arg}; run {hint}")
            return 1
        if existing == rendered and _standalone_inputs_current(
            source_arg, source_path, source_text, includes, sources[1:]
        ):
            print(f"Current: {out_path} matches current Markdown {source_arg}")
            return 0
        print(f"Stale: {out_path} does not match current Markdown {source_arg}; run {hint}")
        return 1
    _atomic_write(
        out_path,
        rendered,
        replace=existing is not None,
        source_name=source_path.name,
        expected_digest=_digest(existing) if existing is not None else None,
    )
    print(f"Wrote {out_path} (0600, self-contained Spanish HTML)")
    return 0


def cmd_html(args) -> None:
    try:
        code = render_command(
            args.source,
            list(args.include or []),
            bool(args.check),
            series=list(args.series) if getattr(args, "series", None) else None,
        )
    except (PlanHtmlError, OSError, UnicodeError, RecursionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    raise SystemExit(code)
