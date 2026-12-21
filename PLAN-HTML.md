# Plan HTML

`pm html` renders Markdown plan files as a static Spanish HTML page next to the source file. `pm
html-sync DIRECTORY` is an opt-in foreground command that reconciles recognized plan Markdown files in
one explicit trusted directory (never recursive). Neither command resolves a PM project, reads
`.pm-state.json`, touches plugin data, binds or starts PM sessions, runs hooks, installs a background
service, or loads anything automatically in new Claude Code, Codex or OpenCode sessions. `pm html-sync
--watch` only runs while you leave it running in the foreground.

```sh
pm html SOURCE.md
pm html SOURCE.md --include relative.md [--include another.md ...]
pm html PRD.md --series SPEC.md WORKPLAN.md [--include relative-spec.md ...]
pm html SOURCE.md --check
pm html-sync DIRECTORY
pm html-sync DIRECTORY --check
pm html-sync DIRECTORY --series PRD.md SPEC.md WORKPLAN.md [--include relative.md ...]
pm html-sync DIRECTORY --watch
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

# Three linked pages for one PRD → Spec → Workplan series
pm html PRD.md --series spec-multi-harness.md workplan.md
pm html PRD.md --series spec-multi-harness.md workplan.md \
  --include specs/foo/spec.md

# Check every page of the series without writing
pm html PRD.md --series spec-multi-harness.md workplan.md \
  --include specs/foo/spec.md --check
```

| Primary file | Output beside it |
| --- | --- |
| `prd.md`, `proposal.md` | `prd.html` |
| `design.md`, `spec.md`, `spec-dev.md` | `spec.html` |
| `tasks.md`, `workplan.md` | `workplan.html` |
| any other `*.md` plan, including a named `spec-<name>.md` | same stem + `.html` |

`--check` is deterministic: it compares the existing output with what the current primary Markdown and
the explicit includes would generate. It exits `0` when current, and `1` when the output is missing or
stale. A stale or missing report names the current Markdown source and prints the full recommended
command, including every `--include`, quoted with `shlex.join`; it does not rewrite the HTML. Re-run
without `--check` to update. With `--series`, `--check` reports every page of the series (all missing
and/or stale pages) without writing and prints the full series regeneration hint, including every
`--include`.

## Series: PRD → Spec → plan de trabajo

`--series SPEC.md WORKPLAN.md` turns one explicit PRD plus its Spec and Workplan into three independent,
self-contained pages beside the sources. It reads only the three positional files and the explicit
`--include` files; there is no directory scanning or implicit lookup.

- **All three roles are required.** The primary file must be a PRD (`prd.md` or `proposal.md`). The
  `--series` Spec must be `design.md`, `spec.md`, `spec-dev.md` or a named `spec-<name>.md` such as
  `spec-multi-harness.md` (its output keeps its own stem, e.g. `spec-multi-harness.html`). The Workplan
  must be `tasks.md` or `workplan.md`. Names are matched case-insensitively for the fixed aliases.
- **Same directory, explicit and safe.** All three files must be regular `.md` files in the PRD's
  directory. Bare sibling names are resolved relative to the PRD's directory (so an absolute primary
  works from any working directory); explicit relative paths with directory parts stay relative to
  the working directory and must still resolve to that same directory. Paths with `..` traversal,
  paths in another directory, duplicate/hard-linked files, colliding output names, symlinks
  (including parent symlinks) and non-regular files are rejected.
- **Includes belong to the Spec page.** `--include` accepts relative `.md` paths inside the PRD
  directory and attaches them only to the Spec page as optional extra specs. PRD and Workplan pages
  embed only their own Markdown. An include that repeats a series file or another include is rejected.
- **All-or-nothing preflight.** Every source is read, validated and rendered, and all three existing
  output ownership checks run before the first write. An invalid source, include, contract or foreign
  output leaves all three pages untouched. Successful writes stay atomic and owner-only (`0600`).
- **Linked reading path.** Each page carries a connected three-step numbered path **1 PRD · Por qué
  y qué** → **2 Spec · Cómo funciona** → **3 Plan · Ejecución y validación**, marks the current page
  with `aria-current="page"`, links the other two with URL-encoded relative filenames (including
  `#`, `?`, spaces and `:`), and adds previous/next navigation. Single-plan pages never emit sibling
  links or dead pager links.

## Opt-in directory sync: `pm html-sync`

`pm html-sync DIRECTORY` reconciles the **immediate entries** of one explicit trusted directory; it
never walks subdirectories. With no flags it makes one pass over only these recognized filenames and
ignores `README.md` and unrelated Markdown:

| Recognized Markdown in DIRECTORY | Stage | Output beside it |
| --- | --- | --- |
| `prd.md`, `proposal.md` | PRD | `prd.html` |
| `design.md`, `spec.md`, `spec-dev.md` | Spec | `spec.html` |
| `spec-<name>.md` | Spec | same stem + `.html` |
| `tasks.md`, `workplan.md` | Workplan | `workplan.html` |
| `architecture.md`, `testing-plan.md` | standalone | `architecture.html`, `testing-plan.html` |

- **One pass, deterministic set.** When exactly one PRD, one Spec and one Workplan are present, they
  become the same linked three-page series as `pm html --series`. If any stage is missing, every
  present recognized file is rendered standalone without sibling links. `architecture.md` and
  `testing-plan.md` are always standalone. Filenames are matched case-insensitively for fixed aliases,
  never by guessing paths from document text.
- **Ambiguity and collisions fail closed.** A complete PRD + Spec + Workplan set with more than one
  candidate in a stage is rejected until you pass `--series PRD.md SPEC.md WORKPLAN.md` with bare
  filenames in DIRECTORY; those three become the series and other recognized files render standalone.
  `--series` selects the linked series but does not narrow the pass: every other recognized filename
  in DIRECTORY is still reconciled as standalone, subject to the same collision checks. Any output
  collision (for example `prd.md` plus `proposal.md`, or two files mapping to `spec.html`), wrong
  role, missing file, traversal, symlink, special file, invalid source or foreign output aborts the
  pass before writing anything. Existing HTML is never unlinked when a source disappears.
- **Includes belong to the series Spec page.** Repeatable `--include RELATIVE.md` paths are resolved
  inside DIRECTORY with the same relative-only, no-traversal, symlink, duplicate and size rules as
  `pm html`. They attach only to the Spec page of the explicit or detected series, only when a series
  is generated, and never to standalone pages.
- **Bounded aggregate work.** A sync directory may have at most 64 recognized files and at most 64
  explicit includes. All recognized Markdown plus includes together may total at most 4 MiB, and the
  rendered pages together at most 16 MiB. Recognized counts, per-file sizes and aggregate input sizes
  are rejected during preflight before rendering or writing; rendered output stops at the aggregate
  cap. Old outputs are read and compared one at a time rather than retained together. Watch state
  scans the directory as a stream, stops at an overflow marker above 64 recognized files without
  retaining extra signatures, and recovers when the recognized set shrinks back within the cap.
- **Check, private mode and unchanged sync.** `--check` reports every missing, stale or invalid page
  without writing and exits `0` only when all recognized outputs exist, match fresh renders, are valid
  and have private mode `0600`; otherwise it exits `1`. A matching `0644` HTML is reported as stale.
  A sync pass reads fresh sources and compares each existing generated output before writing;
  unchanged private outputs keep their content, inode and mtime, while a non-`0600` matching output is
  restored with a normal atomic `0600` write. Changed pages use the same atomic `0600` writes,
  ownership marker checks, limits and validation as `pm html`. After any changed pass, the sync
  re-renders from fresh sources and verifies outputs and mode again; concurrent source or output
  replacement fails the pass with a clear retry error instead of reporting success. An invalid entry
  or setup error (ambiguous set, collision, symlink, traversal, foreign output, malformed contract or
  missing include) can abort `--check` with a clear error before individual missing/stale reports are
  printed; it still never writes. `--check` and a sync pass with no writes compare directory
  signatures from before the attempt and at conclusion, so an atomic save after rendering but before
  comparing fails with a retry error instead of reporting a stale success.
- **Trusted directory and concurrency limit.** `pm html-sync DIRECTORY` and `pm html` are for one
  explicit trusted directory, not an adversarially shared one. Preflight ownership and version checks
  are repeated after the temporary file is written and fsynced, immediately before `os.replace`
  (`os.link` keeps creation no-clobber), but a narrow TOCTOU race remains in that last POSIX call and
  between validation and reads/listings. Concurrent edits during a pass are detected as drift, not
  prevented by locks; the watcher retries them, while single passes and `--check` fail with a retry
  error. Input paths are expanded once and made absolute without following symlinks, so a literal
  relative `./~/plans` stays under the current directory instead of re-expanding to `$HOME/plans`;
  leading-`~` rules for `--series` are unchanged.
- **Foreground watch.** `--watch` (mutually exclusive with `--check`) prints a startup line, makes one
  initial pass, then polls about twice a second for creations, edits and atomic replacements of the
  recognized directory files, their generated outputs and explicit includes. The directory path is
  revalidated as a real directory before every listing, so a directory replaced by a symlink is never
  followed. Unchanged polls do no renders or writes. Errors are printed to stderr without exiting the
  watcher, drift failures are retried, stable errors are not retried in a loop, and the next corrected
  change recovers automatically. Ctrl-C stops it cleanly. It uses no background threads, installs
  nothing and starts no service; pages are updated only while you keep the command running.

## Reading interface

The page is a static Spanish field guide: warm paper, dark ink and teal accents, restrained semantic
status colors, sans-serif body paired with serif major headings, generous whitespace, a compact
role-and-stage header, a connected three-column stepper for series pages, a sticky desktop sidebar
with the in-page index and a compact native `<details>` index on small screens, visible disclosure
arrows, visible keyboard focus, clear `:target` highlighting, touch-sized controls, reduced-motion
handling and print styles. It has no JavaScript, external fonts, stylesheets, images or network
requests.

Information is staged for reading: first the authored summary or, for plain Markdown, a bounded
**Extracto del documento** preferring prose under Resumen / Resultado esperado / Objetivo / Problema
(including numbered headings) and falling back to the first meaningful prose; then one collapsed
**Ficha del documento** panel for diagnostics and missing fields, with the approval kept
visible; scope and limits; the document map; a connected flow diagram; step details; and direct
traceability. The compact generic guiding line is secondary to authored content. Flow branches render
as a connected tree: desktop shows the source step on the left and its separately labelled branches
to the right with CSS spine/connector lines, the edge type separate from the author-written condition
(`etiqueta`), an inline endpoint arrow and a clear target; narrow screens stack into a vertical fork
for each source step. Each step links back to the map and its diagram card.

Plain Markdown without a `pm-flow` contract is still useful: the **Lectura guiada** section renders
real content by heading with a connected outline and bounded quoted excerpts, progressive-disclosure
sections, and readable lists, tables, blockquotes and code blocks. Narrow-screen tables stack rows
with visible per-cell header labels so short IDs stay intact and the page does not overflow
horizontally. Preview work is bounded: very large or complex documents fall back to a bounds notice
with the exact source in **Fuentes**, oversized tables are capped with a notice, and inline formatting
is skipped for long paragraphs rather than amplified. YAML frontmatter, `pm-flow` metadata, headings
inside code/example fences and metadata/example sections are skipped for navigation. Everything is
escaped and inert: raw HTML and Markdown links are never turned into active markup, scripts, event
handlers or network requests. The exact original Markdown is always preserved escaped in closed
**Fuentes** details with its original line endings.

## Sources and safety

- **Explicit sources only.** `pm html` reads `SOURCE.md` and only the files passed with `--include` (or,
  with `--series`, only the three explicit series files plus `--include` for the Spec). It does not
  search directories, expand globs, read `specs/*/spec.md` on its own or follow links to other plans.
  Pass every extra file explicitly, relative to the directory of `SOURCE.md`. `pm html-sync` reads
  only the recognized immediate filenames in the one explicit DIRECTORY you pass (or the explicit
  `--series` files) plus its explicit `--include` files; it never recurses and never reads unrelated
  Markdown.
- **Regular files only.** The source and each include must be regular `.md` files without NUL bytes.
  Absolute include paths, `..` traversal, symlinks (including in any parent directory of the primary
  file or an include), directories, FIFOs and other special files are rejected before anything is
  written. Series files must share the PRD directory; traversal, foreign directories, duplicate or
  hard-linked files and output collisions are rejected too.
- **Bounded and validated input.** Each source is capped at 2 MiB, all inputs together at 4 MiB, and
  rendered output at 6 MiB per page. For `pm html-sync`, all recognized files plus explicit includes
  share the 4 MiB input cap, directories are limited to 64 recognized files and 64 includes, and total
  rendered output is capped at 16 MiB. A `pm-flow` contract is limited to 200 steps, 400 edges, 400
  trace items and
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
- **No automatic loading or installation.** Neither the plugin hooks nor a client session start,
  load or display the page automatically. `pm html-sync --watch` is the only watch mode: an explicit
  foreground command you run yourself, with no background threads, service, hook, installer or network
  fetch. It keeps only the recognized files in its trusted DIRECTORY updated while it runs.

## Private path and user review

The generated page stays beside your source, for example inside a private project folder or checkout,
with mode `0600`. It embeds the exact Markdown of the primary file and every include, plus the
`pm-flow` contract, escaped for display. Treat the HTML as private until you review it and decide
where it goes; neither command uploads or publishes anything, and this repository defines no hosted
preview path.

The page never approves, verifies or executes a plan. It shows author-declared values and labels
missing information as **Pendiente**. Your review and approval remain manual. The role-specific
**Vista rápida**, summary, explicit pending decisions and approval status appear before the map. Status
meanings shown in the page are:

- **Propuesto** — declared proposed, not yet verified.
- **Verificado** — the author declared it verified.
- **Pendiente** — missing or not declared; also used for missing trace variants.

## Optional `pm-flow` contract

The primary Markdown may contain one fenced `pm-flow` JSON block in explicit conservative syntax: the
opening and closing fences must start at column zero at top level. Only a block meeting that syntax
supplies metadata; indented fences (including 2-space list indentation), fences inside `<pre>` blocks,
fences inside HTML comments (including multiline comments), nested fences, and fences whose info line
contains an HTML comment are ignored. Without a qualifying block, plain Markdown still renders as a
useful document: **Lectura guiada** presents its headings, outline, excerpts and readable lists,
tables, blockquotes and code; the missing metadata (summary, decisions, scope, limits, approval, flow
and traceability) is collected compactly as **Pendiente** in **Vista rápida** instead of empty
sections, and the exact escaped Markdown for each file is still shown. The bounded **Extracto del
documento** prefers the first prose under Resumen / Resultado esperado / Objetivo / Problema
(including numbered headings) and falls back to the first meaningful prose. Nothing is inferred from
the prose.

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
accessible statuses (text, not color alone), native `<details>` examples and progressive disclosure
with visible arrows and closed exact sources, a responsive HTML flow diagram connected by source step
with CSS branching connectors, linked targets, labelled arrows and the author-written conditions
shown directly on the map (small inline SVG arrows), a sticky desktop sidebar and compact mobile index
plus in-page map with back links, and wrapping/stacking styles so content does not force horizontal
overflow on a 390px-wide viewport. Keyboard focus, `:target` highlighting, touch-sized controls,
reduced-motion handling and print styles are included. Each identified source file is shown as exact
HTML-escaped Markdown, preserving its original line endings (including CRLF). In a `--series`, the
three numbered pages link to each other with URL-encoded relative filenames, mark the current page and
provide previous/next navigation; single-plan pages contain no sibling links.

## Planning with Files (E21) stays separate

`pm html` reads only the Markdown files you name explicitly on the command line. If you explicitly pass
a PWF-named Markdown file (for example `task_plan.md`) as `SOURCE.md` or `--include`, it is rendered
like any other explicit Markdown file. `pm html` does not automatically access, discover, read, select,
create, validate, attest or modify PWF plans (`task_plan.md`, `findings.md`, `progress.md`), does not
change or rely on `PWF_PLAN_ROOT`, and stores no PWF-to-PM link or sync. E21 and the optional
`/pm-flow:plan-pm` handoff are unchanged. Rendering a Markdown plan to HTML is an independent explicit
step (`pm html` or `pm html-sync`); it does not replace or merge a PWF plan, and it does not change
the PM `workplan.md`.
