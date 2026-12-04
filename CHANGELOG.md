# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.2.0] - 2026-12-04

### Added
- `emb1c brief "<task>"`: local index (`.emb1c/index.json`) that ranks the likely files for a task, with symbol line ranges, related tests, files that use the matched symbols, scoped rules, contexts and a calibrated `confidence`.
- Symbol extraction for Go, Rust, Java, C#, Kotlin, PHP, Swift, Ruby, C and C++ (in addition to Python and JS/TS), with brace-matched line ranges.
- Documentation and configuration files (`.md`, `.rst`, `.yaml`, `.toml`, `.json`, `.sql`, `.ini`, `Dockerfile`, `Makefile`) are indexed by path and by headings or top-level keys.
- Portuguese vocabulary (about 450 words) and a per-project `glossary` in `config.yaml` so tasks in Portuguese match English identifiers.
- `emb1c check`: runs the configured checks without completing a task.
- `emb1c plan list`, `plan release`, `context remove`, `context refresh` and `rule remove`.
- `check_timeout` and `claim_ttl_minutes` settings. Stale claims are listed by `emb1c status`.
- `emb1c scan` summarizes large repositories by directory and detects the stack from file extensions when there is no manifest.
- `root` is shown in `--plain` and `--json` output of `status`, `plan next` and every command that changes state.
- `emb1c init` creates or updates `.gitignore` with the files emb1c generates.
- `scripts/eval_brief.py` reproduces the ranking measurements against Git history.
- GitHub Actions: tests on Linux, Windows and macOS (Python 3.11 and 3.13), `ruff` and `mypy`.

### Changed
- Plan changes run under an exclusive lock on `.emb1c/.lock`, and state files are written atomically.
- File locking between tasks detects overlap between files, directories and globs.
- `emb1c done` accepts directory and glob scopes and ignores `.gitignore` when checking for out-of-scope changes.
- `pack` marks its numbers as estimated and counts `AGENTS.md` in the cost.
- The `AGENTS.md` protocol block is 4 lines and starts with `emb1c brief`.
- Task files are written only when their content changes (adding tasks to large plans is much faster).
- The version now lives only in `src/emb1c/__init__.py`.

### Fixed
- Task file paths that start with a dot (for example `.github/workflows/ci.yml`) lost the leading dot.
- Rule IDs are no longer reused after a rule is removed.
- A check that exceeds its timeout is killed instead of hanging `done`.

## [0.1.0]

### Added
- Initial release: `.emb1c/` store, shared context with SHA-256 stale detection, plans with claiming, scoped rules, `scan`, `pack`, `done` quality gates and `AGENTS.md` sync.
