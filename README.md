# emb1c

Zero-LLM Python CLI for AI coding agent orchestration, living shared memory (`.emb1c/`), lightweight multi-agent coordination, and measurable token savings across **Kiro, Claude Code, Cursor, Codex, Gemini CLI and Antigravity**.

## Architecture

`emb1c` follows Clean Architecture:

- `src/emb1c/domain/` — Pure entities, domain errors, port protocols, and business rules.
- `src/emb1c/application/` — Use-case services (`ContextService`, `PlanService`, `PackService`, `WorkspaceService`, `BriefService`, `HookService`).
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
# Initialize .emb1c/ and generate AGENTS.md (natively read by Kiro and other agents)
# Auto-detects common test runners for `checks` and updates .gitignore
emb1c init
emb1c init --language pt-BR
emb1c sync

# Also install agent hooks and build the index (see "Agent hooks" below)
emb1c init --agent kiro --agent claude --agent codex --agent cursor --agent antigravity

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

## Agent hooks

`emb1c init --agent <name>` (repeatable; `kiro`, `claude`, `codex`, `cursor`, `antigravity`) installs hooks so the agent gets the `brief` without having to decide to call it. The command also builds the index, so the first hook call does not hit a timeout. It only touches what it owns: `remove` deletes the same entries and nothing else, and entries you wrote in the same files are kept.

| Agent | File written | What the hooks do |
| --- | --- | --- |
| Kiro | `.kiro/agents/emb1c.json` (use it with `/agent swap emb1c` or `kiro-cli chat --agent emb1c`) | On each prompt that looks like a task, inject the `brief`. At session start, list plans in progress and stale contexts. Before a write, block it when `require_approval` is on and the file is outside the claimed, approved task (exit code 2, the reason goes to the agent). After a write, log the call. |
| Claude Code | `.claude/settings.local.json` (personal file, merged into `hooks`) | Same as Kiro, through `UserPromptSubmit`, `SessionStart`, `PreToolUse` and `PostToolUse` on `Edit`, `Write` and `NotebookEdit`. Check that the file is not committed. |
| Codex | `.codex/hooks.json` | Same, with the write gate on `apply_patch`: the file paths are read from the patch text, and the write is blocked if any of them is out of scope. Codex skips hooks until you review and trust them with `/hooks`, and only reads project hooks from trusted projects. |
| Cursor | `.cursor/hooks.json` (`version: 1`) | `beforeSubmitPrompt` cannot add context, so it stores the prompt and the first `postToolUse` after it injects the `brief` (`additional_context`). That is after the agent's first tool call. `sessionStart` adds the session summary and `preToolUse` on `Write` gates writes with a JSON `permission`. Cursor treats malformed `preToolUse` output as a denial, so every answer is valid JSON. |
| Antigravity | `.agents/hooks.json`, key `emb1c` (other keys are kept) | Same injection and compact session summary (`checks`, `plans`, `contexts`, `rules`). `PreInvocation` injects once per user prompt; `PreToolUse` (`pre-write`) enforces `require_approval` and logs telemetry; `PostToolUse` (`log`) tracks distinct writes and warns when 3+ files are edited without an active plan. |

Only Kiro and Antigravity were run against the real CLI. The Claude Code, Codex and Cursor files follow their documentation and are covered by unit tests, but none of these three CLIs was available to test.

Rules the hooks follow:

- They never fail the agent. Any error, invalid input, or a directory without `.emb1c/` produces no output and exit code 0.
- Only prompts of at least 20 characters and 4 words are considered (except when `require_approval: true`, where even short prompts receive `APPROVAL REQUIRED` / `APPROVAL GATE ACTIVE`). `hook prompt` re-reads `.emb1c/config.yaml` on every prompt and appends a compact `emb1c config:` summary (invalidating dedupe if config changed). When the index is missing, `confidence != high`, or more than half of the terms fall into `not_found_in_code`, the hook appends `ACTION REQUIRED` asking the agent to run `emb1c brief` manually. Brief injection is capped at 600 estimated tokens (or 350 when `token_saver: true`).
- The `log` (`postToolUse`/`PostToolUse`) hook tracks distinct edited files and warns when 3+ files are modified without an active plan (unless `allow_plan_create: false`).
- The hooks do not build the index. Run `emb1c init --agent ...` or `emb1c brief` once.
- Each call is appended to `.emb1c/usage.jsonl` (event, tool, path, confidence, tokens; never the prompt text; rotated at 256 KB). Use it to check whether the injection happens and what it costs.
- An existing `.kiro/agents/emb1c.json` that emb1c did not write is left untouched. An invalid `.agents/hooks.json` is not modified.
- The hooks call `emb1c` from `PATH`. If it is missing, the agent shows a warning and lets the tool run, so the write gate is off.
- For Antigravity (`run_command`), Claude Code (`Bash`), Kiro (`execute_bash`) and Cursor (`Shell`), `PreToolUse` also inspects shell commands and blocks obvious file-writing commands (`sed -i`, `tee`, `rm`, `mv`, `cp`, `>`, `python -c` writes, etc.) when `require_approval: true` is active without an approved unrestricted task or global `emb1c allow`. `emb1c done` and `emb1c check` (`plan-gate`) remain the final verification against git changes.
- Antigravity's exit-code contract for hooks is undocumented, so its hooks always exit 0 and answer with JSON.

Whether the injected brief lowers agent cost has not been measured. Check `usage.jsonl` and the credits of your own runs before relying on it.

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

`emb1c brief "<task>"` answers "where do I start?" in one call, without an LLM. It keeps a local index in `.emb1c/index.json` (symbol names with line ranges, decorator/router HTTP paths for FastAPI/Flask/Express/Spring, paths and docstring summaries for Python, JS/TS, Go, Rust, Java, C#, Kotlin, PHP, Swift, Ruby, C and C++; other code files are indexed by path only). Documentation and configuration files (`.md`, `.rst`, `.yaml`, `.toml`, `.json`, `.ini`, `.sql`, `Dockerfile`, `Makefile`, `requirements.txt`) are indexed by path and by their headings or top-level keys; lock files and minified files are skipped. The index updates incrementally from file size and mtime.

Ranking is word-based (camelCase and snake_case are split, accents and plurals are normalized, files under `tests/` rank lower, and less so when the task mentions tests; documentation and config files rank slightly lower unless the task mentions docs, config, install, and similar words). The output has the top files with the matching symbols, line ranges, and `routes=`, up to 3 related test files (`test=`), the files that reference the matched symbols (`used_by=`), the scoped rules for those files, and the contexts that cover them (with `STALE` warnings).

`confidence` says how much to trust the result. Before reporting `not_found_in_code=`, `emb1c brief` falls back to scanning indexed code files for literal text matches. If a queried term or route exists in documentation/README but not in code, the brief emits `doc_code_mismatch=<term>|<doc>` along with `history=` from `git log -S"<term>" --oneline -n 3` so intentional removals are visible. With `require_approval: true`, it also outputs `require_approval=true|plan_required_if_files>=3`. Tasks written in Portuguese are bridged to English identifiers by a built-in vocabulary of about 450 common programming words (verb forms and plurals included). Domain words the vocabulary does not know show up in `not_found_in_code=`. Add them to `glossary` in `.emb1c/config.yaml`:

```yaml
glossary:
  mensalidade: [subscription, charge]
```

Context summaries and bodies also help as a bridge when they cover the right files.

Measured on the Git history of public projects (commit message as the task, changed source files as the answer, top 5 results):

| Project | Indexed files | Cases | Hit in top 5 | Random | First result right |
| --- | --- | --- | --- | --- | --- |
| pytest | 594 | 1097 | 71% | 1% | 49% |
| flask | 177 | 540 | 63% | 4% | 28% |
| requests | 71 | 338 | 67% | 8% | 32% |
| click | 145 | 637 | 74% | 5% | 45% |

Thresholds were tuned on pytest only. In every project `high` hit more often than `medium`, and `medium` more often than `low`. These numbers measure file selection, not token savings.

Other languages, same method (path-only index versus symbol index):

| Project | Language | Indexed files | Cases | Path only | With symbols |
| --- | --- | --- | --- | --- | --- |
| gin | Go | 111 | 834 | 42% | 71% |
| gson | Java | 285 | 960 | 35% | 54% |
| ripgrep | Rust | 141 | 510 | 44% | 44% |

Rust shows no gain because a few very large files (for example `crates/core/flags/defs.rs`, 1100+ symbols) match almost any word, and in ripgrep `high` is not more accurate than `medium`. Length normalization fixed ripgrep but made the other six projects worse, so it is not applied.

Tasks about documentation or configuration files (commits that changed them) are found much less often: hit in top 5 is 14% (pytest), 23% (flask), 31% (requests) and 22% (click), against 1% to 8% for random picks. Treat the result as a hint.

Portuguese tasks over English code, measured on emb1c itself (12 tasks written after the vocabulary was frozen): hit in top 5 went from 1/12 to 9/12. The sample is small and comes from one author.

`related_tests` finds a changed test file in the top 3 in 76% to 79% of commits that changed both source and tests (pytest, flask, click). It does not find tests that only assert on output text, so keep `checks` configured and run `emb1c check` before finishing.

## Auto-generated directory contexts: no gain

`scripts/eval_brief.py history <repo> --with-contexts summary|symbols` adds one context per directory, built from the index (module docstrings or symbol names, 600 characters, 25 files at most), and scores it as `brief` scores real contexts. Same method as above, top 5, answers are the changed source files:

| Project | Baseline hit / first | With `summary` | With `symbols` | Extra tokens per brief |
| --- | --- | --- | --- | --- |
| pytest | 70.6% / 49.0% | 70.7% / 49.2% | 70.7% / 49.2% | 185 to 250 |
| flask | 63.0% / 28.1% | 62.8% / 28.0% | 62.8% / 28.0% | 178 to 180 |
| requests | 67.5% / 32.2% | 67.5% / 32.2% | 67.5% / 32.2% | 108 to 119 |
| click | 73.8% / 45.1% | 73.9% / 45.2% | 73.6% / 45.2% | 78 to 140 |
| gin | 71.1% / 39.9% | 71.5% / 40.2% | 70.7% / 40.0% | 134 to 214 |
| gson | 54.3% / 29.6% | 54.2% / 29.8% | 54.0% / 29.9% | 230 to 310 |
| ripgrep | 44.1% / 24.5% | 44.7% / 24.9% | 44.9% / 24.9% | 67 to 360 |

Differences stay within 0.6 points in both directions and the brief grows by 70 to 360 tokens, so emb1c does not generate contexts from the scan. The index already holds the same names and docstrings. Contexts written by a person or an agent, which carry information the code does not, were not measured here.

## Reproducing the measurements

`scripts/eval_brief.py` evaluates the ranking against the Git history of any local repository. Run it from this repository after changing `src/emb1c/domain/search.py`, the indexer or the vocabulary:

```bash
git clone --filter=blob:none https://github.com/pallets/flask.git /tmp/flask

# commit message as task, changed source files as the answer
uv run python scripts/eval_brief.py history /tmp/flask

# only count answers under a path; compare with a path-only index
uv run python scripts/eval_brief.py history /tmp/pytest --src-prefix src/
uv run python scripts/eval_brief.py history /tmp/gin --no-symbols

# tasks that changed documentation or config files
uv run python scripts/eval_brief.py history /tmp/flask --kind docs

# related test discovery (hit in top 3)
uv run python scripts/eval_brief.py tests /tmp/pytest --src-prefix src/ --test-prefix testing/ --limit 3

# Portuguese tasks written by hand (answers are emb1c's own files and may need updating after renames)
uv run python scripts/eval_brief.py cases . scripts/cases/emb1c_pt.json
uv run python scripts/eval_brief.py cases . scripts/cases/emb1c_pt.json --no-vocab

# try a different constant without editing the code
uv run python scripts/eval_brief.py history /tmp/flask --tune DOC_FILE_FACTOR=0.5
```

The index is built from the current checkout, so commits that touched files that no longer exist are skipped. Use the same repositories before and after a change.

## What `pack` reports

`emb1c pack` prints `pack_tokens`, `overhead_tokens`, `raw_tokens` and `saved`, always marked `estimated`. Tokens are estimated as 1 per 4 characters, which is a rough rule and can be off by 20% or more for code. `raw_tokens` is the cost of reading every context body plus the full text of the task files. `overhead_tokens` is the size of `AGENTS.md`, which the agent loads in every session, and it is counted against the pack. `saved` is the comparison of `pack_tokens + overhead_tokens` with `raw_tokens`. It is not a measurement of what an agent would actually spend, since agents rarely read everything. The next section has the measured effect on agent cost.

## Measured effect on agent cost

Savings are not demonstrated. Kiro CLI runs (claude-sonnet-5), credits as reported by the CLI, same prompt on both sides, every run verified with a hidden test (the full suite was also run for the first task on the private project, and no run broke an existing test there):

| Project | Task | Runs per side | Credits without emb1c | Credits with emb1c | Agents that used emb1c |
| --- | --- | --- | --- | --- | --- |
| pytest (274 files) | change a summary line | 2 | 3.9 avg | 3.4 avg | 2 of 2 |
| private Python project (123 files) | add a field and show it, identifiers named in the prompt | 5 | 3.5 avg | 4.0 avg | 1 of 5 |
| private Python project (123 files) | trim spaces in user-typed names, no code identifiers in the prompt | 3 vs 2 | 9.9 avg | 8.1 and 11.8 | 1 of 2 |

The differences are smaller than the spread between runs on the same side (for example 7.4 to 11.4 credits without emb1c on the last task). Most agents ignored the `AGENTS.md` protocol and searched the code directly, so these runs mostly measure the agent without the tool. In the pytest runs, both agents that used the `brief` left an existing test failing (the change altered text that another test asserted on), and both agents that did not use it found and fixed that test. What the project measures and ships is file selection accuracy, shared memory and multi-agent coordination, not token savings.
