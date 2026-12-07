# emb1c

Zero-LLM Python CLI for AI coding agent orchestration, living shared memory (`.emb1c/`), lightweight multi-agent coordination, and measurable token savings across **Kiro, Claude Code, Cursor, Codex, Gemini CLI and Antigravity**.

## Architecture

`emb1c` follows Clean Architecture:

- `src/emb1c/domain/` — Pure entities, domain errors, port protocols, and business rules.
- `src/emb1c/application/` — Use-case services (`ContextService`, `PlanService`, `PackService`, `WorkspaceService`, `BriefService`, `HookService`).
- `src/emb1c/infrastructure/` — Filesystem `.emb1c/` store, SHA-256 file hasher, AST/JS-TS code scanner, Git/shell runner, and `AGENTS.md` sync writer.
- `src/emb1c/interface/` — Composition root, Typer CLI boundary, zero-dependency MCP `stdio` server (`emb1c mcp`), hook entrypoints, and dual renderer (`rich` TTY vs `--plain`/`--json`).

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
# Initialize .emb1c/ and generate AGENTS.md (natively read by Kiro and other agents)
# Auto-detects common test runners for `checks` and updates .gitignore
emb1c init
emb1c init --language pt-BR
emb1c sync

# Register emb1c MCP server once globally (Kiro, Antigravity, Cursor, Claude Code)
emb1c mcp --install kiro
emb1c mcp --install antigravity

# Undo init: deletes .emb1c/, the emb1c block in AGENTS.md, the .gitignore entries and the hooks emb1c wrote (asks first; --yes skips)
emb1c remove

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
# After checking that a STALE context still matches the code, recompute its hashes
emb1c context refresh api-rules
# Add one more fact later (500 characters, existing STALE tracking is kept)
emb1c context append api-rules "Errors follow RFC 7807." --covers src/api/errors.py
emb1c context remove api-rules

# Path-scoped rules/pitfalls (priority: must or prefer) automatically injected by emb1c pack/brief
emb1c rule add --scope "src/api/*" --priority must "Always return errors in RFC 7807 format"
emb1c rule list
emb1c rule remove R01

# Architecture decisions and intentional removals (.emb1c/decisions.md)
emb1c decision add "Unified photo endpoint" --why "Removed GET /photo/{id} on purpose; do not recreate"
emb1c decision list

# Plans (full or --quick) + lightweight multi-agent claiming & file-conflict locking
emb1c plan create "JWT Auth"
emb1c plan list
emb1c plan add-task "Add /login endpoint" --role coder --file src/api/auth.py --criteria "Return signed JWT"
emb1c plan create "Quick date filter" --quick --file src/orders.py
emb1c plan next --claim kiro-1

# Optional review step (require_approval: true in config.yaml): read .emb1c/plans/<slug>/PLAN.md, then approve
emb1c plan approve --plan <slug>

# Ad-hoc write approval when allow_plan_create: false and require_approval: true
emb1c allow
emb1c allow --file src/api/auth.py
emb1c allow --revoke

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
| `language` | `"en"` | Language for generated templates (`PLAN.md`, `TASK.md`, `handoff.md`, `INDEX.md`) and `AGENTS.md` instructions (e.g. `en`, `pt-BR`). |
| `checks` | auto-detected | Shell commands run by `emb1c check` and `emb1c done` (auto-detected on `init` for pytest, npm/pnpm/yarn, Go, Cargo). `emb1c check` warns `UNCONFIGURED` when empty and fails `plan-gate` if 3+ git files changed without an approved plan or `done`. |
| `check_timeout` | `300` | Seconds each check may run. A check that exceeds it is killed and counts as failed. |
| `claim_ttl_minutes` | `120` | Age after which an in-progress claim is listed as stale by `emb1c status`. |
| `require_approval` | `false` | When `true`, `plan create` warns `APPROVAL REQUIRED`, `plan next --claim` and `done` refuse until `emb1c plan approve` is run, hooks surface pending approval, and write hooks block edits (including shell write commands) outside an approved task. |
| `allow_plan_create` | `true` | When `false`, `emb1c plan create` requires `--authorized`, `track_write` and `emb1c check` `plan-gate` do not demand a plan, and `emb1c allow` can grant ad-hoc write approval when `require_approval: true`. |
| `require_command_approval` | `false` | When `true`, `emb1c check` and `emb1c done` require `--approve-commands` (`-y`) before running configured `checks`. |
| `completed_plans` | `"keep"` | Action on `.emb1c/plans/<slug>/` when all tasks finish in `emb1c done`: `"keep"`, `"archive"` (moves to `_archive/`), or `"delete"`. |
| `token_saver` | `false` | When `true`, lowers the `hook prompt` brief budget (350 tokens, 3 files) and instructs the agent via `AGENTS.md` and `hook prompt` to read line ranges (`@start-end`) or `--skeleton` instead of full files. |
| `default_max_tokens` | `2000` | Default budget for `emb1c pack` and `emb1c brief`. |
| `glossary` | `{}` | Extra Portuguese → English words for `emb1c brief` (see below). |

Stale claims are only reported. Free the task with `emb1c plan release <id> --force`.

## Plan approval

Every plan has a review file, `.emb1c/plans/<slug>/PLAN.md`, with its tasks, the files each task will change and the acceptance criteria. With `require_approval: true` in `config.yaml`, `plan create` warns `APPROVAL REQUIRED`, and an agent cannot claim a task (`plan next --claim`) or complete it (`emb1c done`) until you read that file and run `emb1c plan approve --plan <slug>`. Adding a task to an approved plan removes the approval, so the new task is reviewed too. `emb1c done` still checks the changed files against the task files. When `plan create --quick` receives `--file` across multiple architectural layers (`interface`, `repository`, `usecase`, `controller`, `tests`, `docs`), it automatically splits them into ordered tasks with `depends_on` and inferred acceptance criteria. The `require_approval` setting is off by default, so `plan create --quick` keeps working without a human in the loop.

## MCP Server (`emb1c mcp`)

Instead of installing agent-specific hooks per repository, you can register `emb1c mcp` once globally in your IDE/CLI (Antigravity, Kiro, Claude Code, Cursor):

```bash
# Install once globally (merges into existing MCP config without touching other servers)
emb1c mcp --install kiro
emb1c mcp --install antigravity
emb1c mcp --install cursor
emb1c mcp --install claude

# Or install/remove scoped to the current project only
emb1c mcp --install kiro --project
emb1c mcp --uninstall kiro

# Or print the raw JSON snippet
emb1c mcp --print-config
```

When your agent starts, it spawns `emb1c mcp` over `stdio` (zero extra dependencies, JSON-RPC 2.0) and discovers native tools (`emb1c_brief`, `emb1c_status`, `emb1c_plan_create`, `emb1c_plan_next`, `emb1c_check`, `emb1c_done`, `emb1c_context_add`, `emb1c_context_show`, `emb1c_context_refresh`, `emb1c_rule_add`, `emb1c_decision_add`, `emb1c_decisions_list`, `emb1c_scan`), resources (`emb1c://config`, `emb1c://status`, `emb1c://overview`, `emb1c://decisions`), and the `emb1c_task` prompt — always reading `.emb1c/config.yaml` live. In repositories without `.emb1c/`, tools respond cleanly without creating any files.

## Agent hooks (optional / advanced)

For most setups, `emb1c mcp --install <agent>` is the simplest and most portable integration. If you also want event-driven hooks (`emb1c hook prompt|session|pre-write|log|after-tool --agent <name>`), `emb1c` exposes ready-to-use hook entrypoints for `kiro`, `claude`, `codex`, `cursor`, and `antigravity`.

Rules the hooks follow:

- They never fail the agent. Any error, invalid input, or a directory without `.emb1c/` fails open (exit code 0, with `{"decision": "allow"}` / `{"permission": "allow"}` for JSON pre-write hooks).
- `hook prompt` re-reads `.emb1c/config.yaml` on every prompt and appends a compact `emb1c config:` summary (invalidating dedupe if config changed). When the index is missing, `confidence != high`, or more than half of the terms fall into `not_found_in_code`, the hook appends `ACTION REQUIRED` asking the agent to run `emb1c brief` manually. Brief injection is capped at 600 estimated tokens (or 350 when `token_saver: true`).
- `hook log` tracks distinct edited files and warns when 3+ files are modified without an active plan (unless `allow_plan_create: false`).
- The hooks do not build the index automatically; run `emb1c brief` once to warm `.emb1c/.cache/index.json`.
- Each call is appended to `.emb1c/.cache/usage.jsonl` (event, tool, path, confidence, tokens; never the prompt text; rotated at 256 KB).
- `hook pre-write` enforces `require_approval` on file writes and also inspects shell commands (`run_command`, `Bash`, `execute_bash`, `Shell`), blocking obvious file-writing commands (`sed -i`, `tee`, `rm`, `mv`, `cp`, `>`, `python -c` writes, etc.) while allowing read-only, `emb1c`, and test commands. `emb1c done` and `emb1c check` (`plan-gate`) remain the final verification against git changes.

## Security

`checks` in `.emb1c/config.yaml` run through the shell with your user's permissions every time you run `emb1c done`. Review that file before running `done` in a repository you did not create, especially if `.emb1c/` came from a clone or a shared archive. Use `emb1c done --skip-checks` to bypass them in `done`. `emb1c check` also runs them, so the same warning applies.

## Multi-agent safety

- Plan changes (`plan create`, `add-task`, `next --claim`, `release`, `done`) run under an exclusive lock on `.emb1c/.cache/.lock`, so concurrent agents never claim the same task. The lock works across processes on the same machine and may not work on network file systems.
- State files in `.emb1c/` are written atomically (temp file + rename).
- File locking between in-progress tasks detects overlap between files, directories and globs.
- Every command resolves the project root by walking up to the nearest `.emb1c/` (then `.git`). `status`, `plan next` and the mutation commands print `root=` in `--plain` and `"root"` in `--json`, so you can confirm which project they touched.
- `emb1c done` ignores `.emb1c/`, `AGENTS.md` and `.gitignore` when checking for out-of-scope changes.

## Scan output on large repositories

`emb1c scan` lists at most `--max-files` entries (default 60). When the project has more files than that, it expands the largest directories first and replaces the rest with one line per directory (`src/pkg0/|50 files|.py:50`). Directories that do not fit are grouped as `src/(+43 more dirs)|2150 files|.py:2150`. Every file is accounted for in the totals, so the output never looks complete when it is not. The stack comes from manifests (`pyproject.toml`, `package.json`, ...) and, when absent, from file extensions (a language needs at least 3 files and 10% of the project).

## `emb1c brief`

`emb1c brief "<task>"` answers "where do I start?" in one call, without an LLM. It keeps a local index in `.emb1c/.cache/index.json` (symbol names with line ranges, decorator/router HTTP paths for FastAPI/Flask/Express/Spring, paths and docstring summaries for Python, JS/TS, Go, Rust, Java, C#, Kotlin, PHP, Swift, Ruby, C and C++; other code files are indexed by path only). Documentation and configuration files (`.md`, `.rst`, `.yaml`, `.toml`, `.json`, `.ini`, `.sql`, `Dockerfile`, `Makefile`, `requirements.txt`) are indexed by path and by their headings or top-level keys; lock files and minified files are skipped. The index updates incrementally from file size and mtime.

Ranking is word-based (camelCase and snake_case are split, accents and plurals are normalized, files under `tests/` rank lower, and less so when the task mentions tests; documentation and config files rank slightly lower unless the task mentions docs, config, install, and similar words). The output has the top files with the matching symbols, line ranges, and `routes=`, up to 3 related test files (`test=`), the files that reference the matched symbols (`used_by=`), the scoped rules for those files, and the contexts that cover them (with `STALE` warnings).

`confidence` says how much to trust the result. Before reporting `not_found_in_code=`, `emb1c brief` falls back to scanning indexed code files for literal text matches. If a queried term or route exists in documentation/README but not in code, the brief emits `doc_code_mismatch=<term>|<doc>` along with `history=` from `git log -S"<term>" --oneline -n 3` so intentional removals are visible. With `require_approval: true`, it also outputs `require_approval=true|plan_required_if_files>=3`. Tasks written in Portuguese are bridged to English identifiers by a built-in vocabulary of about 450 common programming words (verb forms and plurals included). Domain words the vocabulary does not know show up in `not_found_in_code=`. Add them to `glossary` in `.emb1c/config.yaml`:

```yaml
glossary:
  mensalidade: [subscription, charge]
```

Context summaries and bodies also help as a bridge when they cover the right files.

## What `pack` reports

`emb1c pack` prints `pack_tokens`, `overhead_tokens`, `raw_tokens` and `saved`, always marked `estimated` (1 token ≈ 4 characters). `raw_tokens` is the cost of reading every context body plus the full text of the task files, `overhead_tokens` is the size of `AGENTS.md`, and `saved` compares `pack_tokens + overhead_tokens` against `raw_tokens`.
