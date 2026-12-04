# emb1c

Zero-LLM Python CLI for AI coding agent orchestration, living shared memory (`.emb1c/`), lightweight multi-agent coordination, and measurable token savings across **Kiro, Claude Code, Cursor, Codex, and Gemini CLI**.

## Architecture

`emb1c` follows Clean Architecture:

- `src/emb1c/domain/` — Pure entities, domain errors, port protocols, and business rules.
- `src/emb1c/application/` — Use-case services (`ContextService`, `PlanService`, `PackService`, `WorkspaceService`).
- `src/emb1c/infrastructure/` — Filesystem `.emb1c/` store, SHA-256 file hasher, AST/JS-TS code scanner, Git/shell runner, and `AGENTS.md` sync writer.
- `src/emb1c/interface/` — Composition root, Typer CLI boundary, and dual renderer (`rich` TTY vs `--plain`/`--json`).

## Local Installation

```bash
uv tool install --editable .
```

Or run in development mode:

```bash
uv sync
uv run emb1c --help
```

## Quickstart

```bash
# Initialize .emb1c/ and generate AGENTS.md (4 lines, natively read by Kiro and other agents)
# Also creates or updates .gitignore with .emb1c/ and AGENTS.md
emb1c init
emb1c sync

# Find the likely files for a task (local index, zero tokens)
emb1c brief "add scope filter to rule list" --plain

# Map the repo locally at zero token cost or extract a code skeleton
emb1c scan
emb1c scan --max-files 120
emb1c scan --skeleton src/api/auth.py

# Living shared memory with automatic SHA-256 STALE detection
emb1c context add api-rules --summary "JWT auth and error conventions" --covers src/api/auth.py --body "Use Depends(get_current_user)."
emb1c context list
emb1c context show api-rules
emb1c context remove api-rules

# Path-scoped rules/pitfalls automatically injected by emb1c pack
emb1c rule add --scope "src/api/*" "Always return errors in RFC 7807 format"
emb1c rule list
emb1c rule remove R01

# Plans (full or --quick) + lightweight multi-agent claiming & file-conflict locking
emb1c plan create "JWT Auth"
emb1c plan list
emb1c plan add-task "Add /login endpoint" --role coder --file src/api/auth.py --criteria "Return signed JWT"
emb1c plan create "Quick date filter" --quick --file src/orders.py
emb1c plan next --claim kiro-1

# Task files accept exact paths, directories (src/api) and globs (src/api/*.py)
emb1c plan add-task "Refactor API" --file src/api

# Give a stuck task back (owner via --agent, or --force)
emb1c plan release 01 --agent kiro-1

# Surgical token-budgeted context packing
emb1c pack --task 01 --max-tokens 200

# Run the configured checks without completing a task
emb1c check

# Complete task with quality gates (configured checks + Git scope check) and handoff.md update
emb1c done 01 --summary "Implemented /login endpoint with tests"

# Dashboard (Rich in TTY, compact --plain or --json for agents)
# Shows the detected project root and claims that look abandoned
emb1c status
```

## Configuration (`.emb1c/config.yaml`)

| Key | Default | Meaning |
| --- | --- | --- |
| `checks` | `[]` | Shell commands run by `emb1c check` and `emb1c done`. Any non-zero exit fails (and `done` blocks completion). |
| `check_timeout` | `300` | Seconds each check may run. A check that exceeds it is killed and counts as failed. |
| `claim_ttl_minutes` | `120` | Age after which an in-progress claim is listed as stale by `emb1c status`. |
| `default_max_tokens` | `2000` | Default budget for `emb1c pack`. |

Stale claims are only reported. Free the task with `emb1c plan release <id> --force`.

## Security

`checks` in `.emb1c/config.yaml` run through the shell with your user's permissions every time you run `emb1c done`. Review that file before running `done` in a repository you did not create, especially if `.emb1c/` came from a clone or a shared archive. Use `emb1c done --skip-checks` to bypass them in `done`. `emb1c check` also runs them, so the same warning applies.

## Multi-agent safety

- Plan changes (`plan create`, `add-task`, `next --claim`, `release`, `done`) run under an exclusive lock on `.emb1c/.lock`, so concurrent agents never claim the same task. The lock works across processes on the same machine and may not work on network file systems.
- State files in `.emb1c/` are written atomically (temp file + rename).
- File locking between in-progress tasks detects overlap between files, directories and globs.
- Every command resolves the project root by walking up to the nearest `.emb1c/` (then `.git`). `status`, `plan next` and the mutation commands print `root=` in `--plain` and `"root"` in `--json`, so you can confirm which project they touched.
- `emb1c done` ignores `.emb1c/`, `AGENTS.md` and `.gitignore` when checking for out-of-scope changes.

## Scan output on large repositories

`emb1c scan` lists at most `--max-files` entries (default 60). When the project has more files than that, it expands the largest directories first and replaces the rest with one line per directory (`src/pkg0/|50 files|.py:50`). Directories that do not fit are grouped as `src/(+43 more dirs)|2150 files|.py:2150`. Every file is accounted for in the totals, so the output never looks complete when it is not. The stack comes from manifests (`pyproject.toml`, `package.json`, ...) and, when absent, from file extensions (a language needs at least 3 files and 10% of the project).

## `emb1c brief`

`emb1c brief "<task>"` answers "where do I start?" in one call, without an LLM. It keeps a local index in `.emb1c/index.json` (symbol names with line ranges, paths, docstring summaries for Python, JS and TS; other languages are indexed by path only). The index updates incrementally from file size and mtime.

Ranking is word-based (camelCase and snake_case are split, accents and plurals are normalized, files under `tests/` rank lower, and less so when the task mentions tests). The output has the top files with the matching symbols and their line ranges, the scoped rules for those files, and the contexts that cover them (with `STALE` warnings).

`confidence` says how much to trust the result. With `low`, the brief lists candidates only, reports the task words it did not find in the code (`not_found_in_code=`), and asks for verification with grep. Tasks written in a language different from the code identifiers (for example Portuguese words over English names) match poorly. Context summaries and bodies help as a bridge when they cover the right files.

Measured on the Git history of public projects (commit message as the task, changed source files as the answer, top 5 results):

| Project | Files | Cases | Hit in top 5 | Random | First result right |
| --- | --- | --- | --- | --- | --- |
| pytest | 274 | 1097 | 70% | 2% | 48% |
| flask | 83 | 540 | 65% | 9% | 30% |
| requests | 37 | 338 | 68% | 16% | 35% |
| click | 91 | 637 | 74% | 9% | 47% |

Thresholds were tuned on pytest only. In every project `high` hit more often than `medium`, and `medium` more often than `low`. These numbers measure file selection, not token savings.
