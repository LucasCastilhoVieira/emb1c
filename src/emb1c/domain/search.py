from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal

Confidence = Literal["high", "medium", "low"]

STOPWORDS = frozenset(
    {
        "the", "an", "of", "to", "in", "on", "for", "and", "or", "with", "from", "is", "are",
        "be", "it", "this", "that", "as", "at", "by", "do", "we", "so", "if", "not",
        "de", "da", "das", "dos", "para", "por", "com", "em", "no", "na", "nos", "nas",
        "um", "uma", "os", "que", "se", "ao", "aos", "ou", "sem", "sobre", "ser", "ter",
        "pra", "pro", "mais", "como", "isso", "esse", "essa", "ele", "ela",
    }
)

_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_SPLIT_RE = re.compile(r"[^a-z0-9]+")

SYMBOL_WEIGHT = 3.0
PATH_WEIGHT = 2.0
DOC_WEIGHT = 1.0
CONTEXT_BONUS_WEIGHT = 2.0
SAME_SYMBOL_WEIGHT = 1.5
REFINE_TOP = 100
TEST_FILE_FACTOR = 0.5
DOC_FILE_FACTOR = 0.8
TEST_FILE_FACTOR_WHEN_MENTIONED = 0.8
_TEST_DIRS = frozenset({"test", "tests", "testing", "__tests__", "spec", "specs"})
MAX_SYMBOLS_PER_FILE = 3

HIGH_STRENGTH = 2.5
MEDIUM_STRENGTH = 1.0


@dataclass(slots=True)
class Symbol:
    name: str
    kind: str
    start: int
    end: int


@dataclass(slots=True)
class IndexedFile:
    path: str
    size: int
    mtime_ns: int
    summary: str = ""
    symbols: list[Symbol] = field(default_factory=list)
    symbol_tokens: list[str] = field(default_factory=list)
    routes: list[str] = field(default_factory=list)


FileIndex = dict[str, IndexedFile]


@dataclass(slots=True)
class Candidate:
    path: str
    score: float
    matched: list[str]
    symbols: list[Symbol]


@dataclass(slots=True)
class Reference:
    path: str
    names: list[str]
    count: int


GENERIC_NAMES = frozenset(
    {"main", "init", "test", "setup", "run", "get", "set", "name", "path", "data", "value",
     "type", "self", "args", "kwargs", "close", "open", "read", "write", "load", "save",
     "build", "start", "stop", "update", "create", "delete", "handle", "process", "parse"}
)


def reference_names(symbols: list[Symbol]) -> list[str]:
    names: list[str] = []
    for symbol in symbols:
        base = symbol.name.rsplit(".", 1)[-1]
        if len(base) < 5 or base.startswith("__") or base.lower() in GENERIC_NAMES:
            continue
        if base not in names:
            names.append(base)
    return names


@dataclass(slots=True)
class SearchOutcome:
    candidates: list[Candidate]
    known_terms: list[str]
    unknown_terms: list[str]
    confidence: Confidence
    strength: float = 0.0


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _stem(token: str) -> str:
    if token.endswith("ies") and len(token) > 4:
        token = token[:-3] + "y"
    elif token.endswith("s") and not token.endswith("ss") and len(token) > 3:
        token = token[:-1]
    if token.endswith("ing") and len(token) > 5:
        token = token[:-3]
    elif token.endswith("ed") and len(token) > 4:
        token = token[:-2]
    return token


@lru_cache(maxsize=65536)
def _tokenize_cached(text: str) -> tuple[str, ...]:
    spaced = _CAMEL_RE.sub(" ", text)
    normalized = _strip_accents(spaced).lower()
    seen: dict[str, None] = {}
    for raw in _SPLIT_RE.split(normalized):
        if len(raw) < 2 or raw.isdigit() or raw in STOPWORDS:
            continue
        seen.setdefault(_stem(raw), None)
    return tuple(seen)


def tokenize(text: str) -> list[str]:
    return list(_tokenize_cached(text))


def is_test_path(path: str) -> bool:
    parts = path.lower().split("/")
    name = parts[-1]
    if any(part in _TEST_DIRS for part in parts[:-1]):
        return True
    return (
        name.startswith("test_")
        or name.endswith(("_test.py", ".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.js"))
    )


DOC_SUFFIXES = frozenset(
    {".md", ".markdown", ".rst", ".yaml", ".yml", ".toml", ".json", ".sql", ".ini", ".cfg"}
)
DOC_NAMES = frozenset({"dockerfile", "makefile", "requirements.txt"})
DOC_INTENT = frozenset(
    {
        "readme", "doc", "documentation", "docs", "config", "configuration", "yaml", "json",
        "toml", "markdown", "changelog", "install", "installation", "docker", "dockerfile",
        "makefile", "setting", "sql", "schema", "migration", "dependency", "requirement",
        "ci", "workflow", "license", "ini", "cfg", "rst",
    }
)


def is_doc_path(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    if name in DOC_NAMES:
        return True
    dot = name.rfind(".")
    return dot > 0 and name[dot:] in DOC_SUFFIXES


def _path_tokens(path: str) -> set[str]:
    stem = path.rsplit(".", 1)[0] if "." in path.rsplit("/", 1)[-1] else path
    return set(tokenize(stem))


def symbol_token_list(symbols: list[Symbol]) -> list[str]:
    seen: dict[str, None] = {}
    for symbol in symbols:
        for token in tokenize(symbol.name):
            seen.setdefault(token, None)
    return list(seen)


class _FileTokens:
    __slots__ = ("entry", "symbols", "path", "doc", "_symbol_map")

    def __init__(self, entry: IndexedFile) -> None:
        self.entry = entry
        self.symbols = set(entry.symbol_tokens)
        self.path = _path_tokens(entry.path)
        route_text = " ".join(entry.routes)
        self.doc = set(tokenize(f"{entry.summary} {route_text}".strip()))
        self._symbol_map: dict[str, list[Symbol]] | None = None

    def all(self) -> set[str]:
        return self.symbols | self.path | self.doc

    @property
    def symbol_map(self) -> dict[str, list[Symbol]]:
        if self._symbol_map is None:
            mapping: dict[str, list[Symbol]] = {}
            for symbol in self.entry.symbols:
                for token in tokenize(symbol.name):
                    mapping.setdefault(token, []).append(symbol)
            self._symbol_map = mapping
        return self._symbol_map


def _best_symbols(
    tokens: _FileTokens, matched: list[str]
) -> tuple[list[Symbol], list[str]]:
    hits: dict[int, tuple[Symbol, list[str]]] = {}
    for token in matched:
        for symbol in tokens.symbol_map.get(token, []):
            entry = hits.setdefault(id(symbol), (symbol, []))
            entry[1].append(token)
    if not hits:
        return [], []
    ranked = sorted(
        hits.values(),
        key=lambda item: (-len(item[1]), item[0].end - item[0].start, item[0].start),
    )
    top_size = len(ranked[0][1])
    best = [item for item in ranked if len(item[1]) == top_size][:MAX_SYMBOLS_PER_FILE]
    return [symbol for symbol, _ in best], best[0][1]


def _confidence(best: Candidate | None, idf_mass: float) -> Confidence:
    if best is None or idf_mass <= 0:
        return "low"
    strength = best.score / idf_mass
    if strength >= HIGH_STRENGTH:
        return "high"
    if strength >= MEDIUM_STRENGTH:
        return "medium"
    return "low"


def search(
    index: FileIndex,
    query: str,
    limit: int = 5,
    context_bonus: dict[str, float] | None = None,
    aliases: Callable[[str], list[str]] | None = None,
) -> SearchOutcome:
    query_terms = tokenize(query)
    if not query_terms or not index:
        return SearchOutcome([], [], query_terms, "low")

    per_file = {path: _FileTokens(entry) for path, entry in index.items()}
    doc_freq: dict[str, int] = {}
    for tokens in per_file.values():
        for token in tokens.all():
            doc_freq[token] = doc_freq.get(token, 0) + 1

    units: list[list[str]] = []
    unknown: list[str] = []
    for term in query_terms:
        if term in doc_freq:
            units.append([term])
            continue
        translated = [t for t in (aliases(term) if aliases else []) if t in doc_freq]
        if translated:
            units.append(translated)
        else:
            unknown.append(term)

    total = len(index)
    idf = {
        t: math.log(1 + (total - doc_freq[t] + 0.5) / (doc_freq[t] + 0.5))
        for unit in units
        for t in unit
    }
    idf_mass = sum(max(idf[t] for t in unit) for unit in units)
    bonuses = context_bonus or {}
    test_factor = (
        TEST_FILE_FACTOR_WHEN_MENTIONED if "test" in query_terms else TEST_FILE_FACTOR
    )
    wants_docs = any(t in DOC_INTENT for t in query_terms) or any(
        f in DOC_INTENT for unit in units for f in unit
    )
    doc_factor = 1.0 if wants_docs else DOC_FILE_FACTOR

    preliminary: list[tuple[float, str, float, list[str]]] = []
    for path, tokens in per_file.items():
        score = 0.0
        matched: list[str] = []
        for unit in units:
            best = 0.0
            chosen = ""
            for form in unit:
                weight = 0.0
                if form in tokens.symbols:
                    weight += SYMBOL_WEIGHT
                if form in tokens.path:
                    weight += PATH_WEIGHT
                if form in tokens.doc:
                    weight += DOC_WEIGHT
                if weight * idf[form] > best:
                    best = weight * idf[form]
                    chosen = form
            if chosen:
                score += best
                matched.append(chosen)
        if not matched:
            continue
        factor = 1.0
        if is_test_path(path):
            factor = test_factor
        if is_doc_path(path):
            factor = min(factor, doc_factor)
        preliminary.append((score * factor + bonuses.get(path, 0.0), path, factor, matched))

    preliminary.sort(key=lambda item: (-item[0], item[1]))
    candidates: list[Candidate] = []
    for _, path, factor, matched in preliminary[:REFINE_TOP]:
        tokens = per_file[path]
        score = sum(
            max(
                idf[f]
                * (
                    (SYMBOL_WEIGHT if f in tokens.symbols else 0.0)
                    + (PATH_WEIGHT if f in tokens.path else 0.0)
                    + (DOC_WEIGHT if f in tokens.doc else 0.0)
                )
                for f in unit
            )
            for unit in units
            if any(f in matched for f in unit)
        )
        best_symbols: list[Symbol] = []
        if any(t in tokens.symbols for t in matched):
            best_symbols, together = _best_symbols(tokens, matched)
            if len(together) >= 2:
                score += SAME_SYMBOL_WEIGHT * sum(idf[t] for t in together)
        elif tokens.entry.routes:
            for route_entry in tokens.entry.routes:
                route_tokens = set(tokenize(route_entry))
                if any(t in route_tokens for t in matched):
                    func_name = route_entry.rsplit("->", 1)[-1].strip() if "->" in route_entry else ""
                    if func_name:
                        for sym in tokens.entry.symbols:
                            if sym.name == func_name or sym.name.endswith(f".{func_name}"):
                                if sym not in best_symbols:
                                    best_symbols.append(sym)
                    break
        score = score * factor + bonuses.get(path, 0.0)
        candidates.append(
            Candidate(
                path=path,
                score=round(score, 2),
                matched=matched,
                symbols=best_symbols,
            )
        )

    candidates.sort(key=lambda c: (-c.score, c.path))
    top = candidates[: max(1, limit)]
    return SearchOutcome(
        candidates=top,
        known_terms=[t for unit in units for t in unit[:1]],
        unknown_terms=unknown,
        confidence=_confidence(top[0] if top else None, idf_mass),
        strength=round(top[0].score / idf_mass, 2) if top and idf_mass else 0.0,
    )


def context_bonus_for(
    query_terms: list[str], contexts: list[tuple[str, list[str]]]
) -> dict[str, float]:
    if not query_terms:
        return {}
    query_set = set(query_terms)
    bonus: dict[str, float] = {}
    for text, covers in contexts:
        overlap = len(query_set & set(tokenize(text))) / len(query_set)
        if overlap <= 0:
            continue
        for path in covers:
            bonus[path] = max(bonus.get(path, 0.0), CONTEXT_BONUS_WEIGHT * overlap)
    return bonus
