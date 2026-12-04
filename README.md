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

# Undo init: deletes .emb1c/, the emb1c block in AGENTS.md and the .gitignore entries (asks first; --yes skips)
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
| `default_max_tokens` | `2000` | Default budget for `emb1c pack` and `emb1c brief`. |
| `glossary` | `{}` | Extra Portuguese → English words for `emb1c brief` (see below). |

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

`emb1c brief "<task>"` answers "where do I start?" in one call, without an LLM. It keeps a local index in `.emb1c/index.json` (symbol names with line ranges, paths and docstring summaries for Python, JS/TS, Go, Rust, Java, C#, Kotlin, PHP, Swift, Ruby, C and C++; other code files are indexed by path only). Documentation and configuration files (`.md`, `.rst`, `.yaml`, `.toml`, `.json`, `.ini`, `.sql`, `Dockerfile`, `Makefile`, `requirements.txt`) are indexed by path and by their headings or top-level keys; lock files and minified files are skipped. The index updates incrementally from file size and mtime.

Ranking is word-based (camelCase and snake_case are split, accents and plurals are normalized, files under `tests/` rank lower, and less so when the task mentions tests; documentation and config files rank slightly lower unless the task mentions docs, config, install, and similar words). The output has the top files with the matching symbols and their line ranges, up to 3 related test files (`test=`), the files that reference the matched symbols (`used_by=`), the scoped rules for those files, and the contexts that cover them (with `STALE` warnings).

`confidence` says how much to trust the result. With `low`, the brief lists candidates only, reports the task words it did not find in the code (`not_found_in_code=`), and asks for verification with grep. Tasks written in Portuguese are bridged to English identifiers by a built-in vocabulary of about 450 common programming words (verb forms and plurals included). Domain words the vocabulary does not know show up in `not_found_in_code=`. Add them to `glossary` in `.emb1c/config.yaml`:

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
