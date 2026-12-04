from __future__ import annotations

from emb1c.domain.autocontext import AUTO_PREFIX, build_auto_contexts
from emb1c.domain.search import FileIndex, IndexedFile, Symbol


def _file(path: str, summary: str = "", *names: str) -> IndexedFile:
    return IndexedFile(
        path=path,
        size=1,
        mtime_ns=1,
        summary=summary,
        symbols=[Symbol(name=n, kind="function", start=1, end=2) for n in names],
    )


def _index() -> FileIndex:
    files = [
        _file("src/api/auth.py", "Login and tokens", "login", "refresh_token"),
        _file("src/api/users.py", "User endpoints", "get_user"),
        _file("src/api/tests/test_auth.py", "", "test_login"),
        _file("src/solo/only.py", "Alone", "run"),
        _file("docs/guide.md", "Guide"),
        _file("tests/test_x.py", "", "test_x"),
        _file("app.py", "Entry point", "main"),
        _file("config.py", "Settings", "load"),
    ]
    return {f.path: f for f in files}


def test_one_context_per_directory_with_enough_files() -> None:
    topics = {c.topic for c in build_auto_contexts(_index())}
    assert topics == {AUTO_PREFIX + "src-api", AUTO_PREFIX + "root"}


def test_tests_and_docs_are_not_covered() -> None:
    covered = {p for c in build_auto_contexts(_index()) for p in c.covers}
    assert "src/api/tests/test_auth.py" not in covered
    assert "docs/guide.md" not in covered
    assert "src/solo/only.py" not in covered


def test_body_modes() -> None:
    api = next(c for c in build_auto_contexts(_index(), "summary") if c.topic.endswith("src-api"))
    assert "auth.py: Login and tokens" in api.body
    symbols = next(c for c in build_auto_contexts(_index(), "symbols") if c.topic.endswith("src-api"))
    assert "auth.py: login, refresh_token" in symbols.body


def test_size_caps() -> None:
    index = {
        f"pkg/m{i}.py": _file(f"pkg/m{i}.py", "x" * 80, "fn") for i in range(60)
    }
    context = build_auto_contexts(index, body_chars=300, max_covers=10)[0]
    assert len(context.covers) == 10
    assert len(context.body) <= 300
    assert context.tokens > 0


def test_generation_is_deterministic() -> None:
    first = build_auto_contexts(_index())
    second = build_auto_contexts(dict(reversed(list(_index().items()))))
    assert [(c.topic, c.covers, c.body) for c in first] == [
        (c.topic, c.covers, c.body) for c in second
    ]
