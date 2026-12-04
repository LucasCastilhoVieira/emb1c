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
# Initialize .emb1c/ and generate AGENTS.md (~20 lines, natively read by Kiro and other agents)
emb1c init
emb1c sync

# Map the repo locally at zero token cost or extract a code skeleton
emb1c scan
emb1c scan --skeleton src/api/auth.py

# Living shared memory with automatic SHA-256 STALE detection
emb1c context add api-rules --summary "JWT auth and error conventions" --covers src/api/auth.py --body "Use Depends(get_current_user)."
emb1c context list
emb1c context show api-rules

# Path-scoped rules/pitfalls automatically injected by emb1c pack
emb1c rule add --scope "src/api/*" "Always return errors in RFC 7807 format"
emb1c rule list

# Plans (full or --quick) + lightweight multi-agent claiming & file-conflict locking
emb1c plan create "JWT Auth"
emb1c plan add-task "Add /login endpoint" --role coder --file src/api/auth.py --criteria "Return signed JWT"
emb1c plan create "Quick date filter" --quick --file src/orders.py
emb1c plan next --claim kiro-1

# Surgical token-budgeted context packing
emb1c pack --task 01 --max-tokens 2000

# Complete task with quality gates (configured checks + Git scope check) and handoff.md update
emb1c done 01 --summary "Implemented /login endpoint with tests"

# Dashboard (Rich in TTY, compact --plain or --json for agents)
emb1c status
```
