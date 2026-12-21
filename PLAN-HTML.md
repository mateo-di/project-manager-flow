# Plan HTML

`pm html` renders Markdown plan files as a static Spanish HTML page next to the source file. It is a
manual command for any terminal session. It does **not** resolve a PM project, read `.pm-state.json`,
touch plugin data, bind or start PM sessions, run hooks, or load anything automatically in new Claude
Code, Codex or OpenCode sessions.

```sh
pm html SOURCE.md
pm html SOURCE.md --include relative.md [--include another.md ...]
pm html SOURCE.md --check
```

In Claude Code, Codex or OpenCode, follow the [pm-html skill](skills/pm-html/SKILL.md).
If your client doesn't discover it, give the agent the absolute path to the trusted checkout:
“Read `/path/to/project-manager-flow/skills/pm-html/SKILL.md` and follow it for my plan.”
From any directory, run `/path/to/project-manager-flow/bin/pm html /path/to/plan.md`
and repeat with `--check`. This requires no client configuration. Open the HTML locally.

## Create, update and check

```sh
# Create or update the page beside the source
pm html prd.md

# OpenSpec change: design.md plus explicitly named specs
pm html openspec/changes/add-export/design.md \
  --include specs/export/spec.md \
  --include specs/audit/spec.md

# Confirm the page matches the current Markdown without writing
pm html openspec/changes/add-export/design.md \
  --include specs/export/spec.md \
  --include specs/audit/spec.md \
  --check
```

| Primary file | Output beside it |
| --- | --- |
| `prd.md`, `proposal.md` | `prd.html` |
| `design.md`, `spec.md`, `spec-dev.md` | `spec.html` |
| `tasks.md`, `workplan.md` | `workplan.html` |
| any other `*.md` plan | same stem + `.html` |

`--check` is deterministic: it compares the existing output with what the current primary Markdown and
the explicit includes would generate. It exits `0` when current, and `1` when the output is missing or
stale. A stale or missing report names the current Markdown source and prints the full recommended
command, including every `--include`, quoted with `shlex.join`; it does not rewrite the HTML. Re-run
without `--check` to update.

## Sources and safety

- **Explicit sources only.** `pm html` reads `SOURCE.md` and only the files passed with `--include`. It
  does not search directories, expand globs, read `specs/*/spec.md` on its own or follow links to other
  plans. Pass every extra file explicitly, relative to the directory of `SOURCE.md`.
- **Regular files only.** The source and each include must be regular `.md` files without NUL bytes.
  Absolute include paths, `..` traversal, symlinks (including in any parent directory of the primary
  file or an include), directories, FIFOs and other special files are rejected before anything is
  written.
- **Bounded and validated input.** Each source is capped at 2 MiB, all inputs together at 4 MiB, and
  rendered output at 6 MiB. A `pm-flow` contract is limited to 200 steps, 400 edges, 400 trace items and
  1000 trace references; exceeding a limit fails cleanly before rendering, without writing or replacing
  the HTML. Malformed or deeply nested `pm-flow` JSON fails cleanly the same way. Only a real top-level
  `pm-flow` block supplies metadata; examples inside HTML comments (including multiline comments), nested
  fences, indented fences, `<pre>` blocks, or a larger fence whose info line contains an HTML comment are
  ignored, not treated as approvals.
- **Output beside the source, restricted and atomic.** PM Flow writes and closes a temporary file,
  then publishes it with `os.link` to avoid replacing a destination created concurrently. Updating
  your own existing generated output uses atomic `os.replace`. Files are created with owner-only
  permissions (`0600`) in the source directory and temporary files are always cleaned up.
- **No unrelated or foreign output is replaced.** An existing output file is only overwritten when it
  carries both the `pm-flow html` generator marker and the same primary source name. Unrelated HTML, or
  HTML generated from another primary such as `prd.md` when running `proposal.md`, is left untouched and
  the command fails.
- **No automatic loading.** Neither the plugin hooks nor a client session generate, load or display the
  page automatically. There is no watch mode and no network fetch.

## Private path and user review

The generated page stays beside your source, for example inside a private project folder or checkout,
with mode `0600`. It embeds the exact Markdown of the primary file and every include, plus the
`pm-flow` contract, escaped for display. Treat the HTML as private until you review it and decide
where it goes; the command uploads or publishes nothing, and this repository defines no hosted
preview path.

The page never approves, verifies or executes a plan. It shows author-declared values and labels
missing information as **Pendiente**. Your review and approval remain manual. The summary, explicit
pending decisions and approval status appear before the map. Status meanings shown in the page are:

- **Propuesto** — declared proposed, not yet verified.
- **Verificado** — the author declared it verified.
- **Pendiente** — missing or not declared; also used for missing trace variants.

## Optional `pm-flow` contract

The primary Markdown may contain one fenced `pm-flow` JSON block in explicit conservative syntax: the
opening and closing fences must start at column zero at top level. Only a block meeting that syntax
supplies metadata; indented fences (including 2-space list indentation), fences inside `<pre>` blocks,
fences inside HTML comments (including multiline comments), nested fences, and fences whose info line
contains an HTML comment are ignored. Without a qualifying block, plain Markdown still renders: the
summary, pending decisions, scope, limits, approval, flow and traceability sections show explicit
**Pendiente** messages, and the exact escaped Markdown for each file is still shown. Nothing is inferred
from the prose.

See [`templates/pm-flow-example.md`](templates/pm-flow-example.md) for a complete, copyable fictional
example with coherent normal, blocked, parallel and recovery routes. The JSON object may declare:

| Field | Meaning |
| --- | --- |
| `version` | Author-declared plan/contract version; absent shows as not declared. |
| `titulo` | Optional page title; otherwise the first Markdown `#` heading or file stem is used. |
| `resumen` | Author-supplied Spanish summary (never generated). |
| `decisiones_pendientes` | Explicit list of open decisions shown in the summary section; absent shows as pending. |
| `alcance` | Scope. |
| `limites` | List of limits. |
| `aprobacion` | `"pendiente"`, `"aprobado"`, `"rechazado"` or `{"estado": ..., "detalle": ...}`. Missing means **Pendiente**; the page never assumes approval. |
| `pasos` | Explicit graph of steps. Each step has `id`, `titulo`, `actor`, `datos`, `conclusion`, `ejemplo`, `estado` (`propuesto`, `verificado`, `pendiente`) and `aristas`. |
| `aristas` | Labelled directed edges from the step to a declared step `destino`, with `tipo` one of `normal`, `exception`, `block`, `wait`, `parallel`, `recovery` (Spanish names also accepted) and optional `etiqueta` with the condition or consequence. Unknown targets or types are errors. |
| `trazabilidad` | Direct lists of `requisitos`, `escenarios`, `tareas` and `pruebas`. Items have `id`, `texto`, `estado` and links: requirements to `escenarios`/`tareas`/`pruebas`; scenarios to `requisitos`/`tareas`/`pruebas`; tasks to `requisitos`/`pruebas`; tests to `escenarios`. Links are direct only: missing lists, empty lists and unknown referenced IDs render as **Pendiente** and are never inferred across variants. |

The block must be valid JSON in the primary file only; multiple or malformed `pm-flow` blocks fail
without writing or replacing the HTML. The rendered page is static and self-contained in Spanish: no
JavaScript, no external styles, fonts, images or network requests. It uses semantic landmarks,
accessible statuses (text, not color alone), native `<details>` examples, a responsive HTML flow
diagram grouped by source step with linked targets and labelled arrows (small inline SVG arrows), a map
with back links, and wrapping styles so content does not force horizontal overflow on a 390px-wide
viewport. Each identified source file is shown as exact HTML-escaped Markdown, preserving its original
line endings (including CRLF).

## Planning with Files (E21) stays separate

`pm html` reads only the Markdown files you name explicitly on the command line. If you explicitly pass
a PWF-named Markdown file (for example `task_plan.md`) as `SOURCE.md` or `--include`, it is rendered
like any other explicit Markdown file. `pm html` does not automatically access, discover, read, select,
create, validate, attest or modify PWF plans (`task_plan.md`, `findings.md`, `progress.md`), does not
change or rely on `PWF_PLAN_ROOT`, and stores no PWF-to-PM link or sync. E21 and the optional
`/pm-flow:plan-pm` handoff are unchanged. Rendering a Markdown plan to HTML is an independent manual
step; it does not replace or merge a PWF plan, and it does not change the PM `workplan.md`.
