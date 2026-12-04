from __future__ import annotations

from pathlib import Path

from emb1c.application.context_service import ContextService
from emb1c.domain.entities import BriefContext, BriefFile, BriefReference, BriefResult
from emb1c.domain.ports import (
    ContextStore,
    IndexStore,
    ReferenceFinder,
    RuleStore,
    SourceIndexer,
    WorkspaceStore,
)
from emb1c.domain.rules import estimate_tokens, match_rules_for_files, truncate_to_tokens
from emb1c.domain.search import (
    Candidate,
    context_bonus_for,
    is_doc_path,
    is_test_path,
    reference_names,
    search,
    tokenize,
)
from emb1c.domain.vocabulary import aliases_for

MIN_SECTION_TOKENS = 40
MAX_RELATED_TESTS = 3
MAX_USED_BY = 5
MAX_REFERENCE_NAMES = 8


class BriefService:
    def __init__(
        self,
        workspace: WorkspaceStore,
        indexer: SourceIndexer,
        index_store: IndexStore,
        contexts: ContextStore,
        rules: RuleStore,
        context_service: ContextService,
        references: ReferenceFinder,
    ) -> None:
        self._workspace = workspace
        self._indexer = indexer
        self._index_store = index_store
        self._contexts = contexts
        self._rules = rules
        self._context_service = context_service
        self._references = references

    def warm_index(self, root: Path) -> int:
        config = self._workspace.load_config(root)
        index, changed = self._indexer.update(root, config, self._index_store.load_index(root))
        if changed:
            self._index_store.save_index(root, index)
        return len(index)

    def build_brief(
        self,
        root: Path,
        task: str,
        max_files: int = 5,
        max_tokens: int | None = None,
    ) -> BriefResult:
        config = self._workspace.load_config(root)
        budget = max_tokens if max_tokens is not None else config.default_max_tokens

        previous = self._index_store.load_index(root)
        index, changed = self._indexer.update(root, config, previous)
        if changed:
            self._index_store.save_index(root, index)

        docs = self._contexts.list_contexts(root)
        query_terms = tokenize(task)
        bonus = context_bonus_for(
            query_terms,
            [(f"{d.topic} {d.summary} {d.body}", d.covers) for d in docs],
        )
        def alias_fn(term: str) -> list[str]:
            return aliases_for(term, config.glossary)

        outcome = search(
            index, task, limit=max_files, context_bonus=bonus, aliases=alias_fn
        )
        confidence = outcome.confidence
        candidates = outcome.candidates

        files = [self._to_brief_file(c) for c in candidates]
        paths = [c.path for c in candidates]

        related_tests: list[BriefFile] = []
        used_by: list[BriefReference] = []
        if confidence != "low":
            shown = set(paths)
            test_index = {p: e for p, e in index.items() if is_test_path(p) and not is_doc_path(p) and p not in shown}
            test_outcome = search(test_index, task, limit=MAX_RELATED_TESTS, aliases=alias_fn)
            related_tests = [self._to_brief_file(c) for c in test_outcome.candidates]

            names = reference_names([s for c in candidates[:3] for s in c.symbols])[:MAX_REFERENCE_NAMES]
            references = self._references.find(root, index, names, exclude=shown)
            used_by = [
                BriefReference(path=r.path, names=r.names, count=r.count)
                for r in references[:MAX_USED_BY]
            ]

        rules_lines: list[str] = []
        contexts: list[BriefContext] = []
        bodies: dict[str, str] = {}
        if confidence != "low":
            matched_rules = match_rules_for_files(self._rules.load_rules(root), paths)
            rules_lines = [f"[{r.id} | {r.scope}] {r.text}" for r in matched_rules]
            path_set = set(paths)
            for doc in docs:
                if not path_set.intersection(doc.covers):
                    continue
                stale = self._context_service.check_staleness(root, doc)
                contexts.append(
                    BriefContext(topic=doc.topic, status=stale.status, summary=doc.summary)
                )
                bodies[doc.topic] = doc.body

        content, tokens, truncated = self._assemble(
            checks=len(config.checks),
            require_approval=config.require_approval,
            confidence=confidence,
            files=files,
            unknown=outcome.unknown_terms,
            related_tests=related_tests,
            used_by=used_by,
            rules=rules_lines,
            contexts=contexts,
            bodies=bodies,
            indexed=len(index),
            budget=budget,
        )
        return BriefResult(
            task=task.strip(),
            confidence=confidence,
            files=files,
            unknown_terms=outcome.unknown_terms,
            related_tests=related_tests,
            used_by=used_by,
            rules=rules_lines,
            contexts=contexts,
            indexed_files=len(index),
            max_tokens=budget,
            tokens=tokens,
            truncated=truncated,
            content=content,
        )

    @staticmethod
    def _to_brief_file(candidate: Candidate) -> BriefFile:
        return BriefFile(
            path=candidate.path,
            score=candidate.score,
            matched=candidate.matched,
            symbols=[f"{s.name}@{s.start}-{s.end}" for s in candidate.symbols],
        )

    @staticmethod
    def _assemble(
        checks: int,
        require_approval: bool,
        confidence: str,
        files: list[BriefFile],
        unknown: list[str],
        related_tests: list[BriefFile],
        used_by: list[BriefReference],
        rules: list[str],
        contexts: list[BriefContext],
        bodies: dict[str, str],
        indexed: int,
        budget: int,
    ) -> tuple[str, int, bool]:
        header = f"confidence={confidence}|files={len(files)}|indexed={indexed}"
        if confidence == "low":
            header += "|verify candidates with grep before editing"
        lines = [header]
        for f in files:
            line = f"file={f.path}|score={f.score}|match={','.join(f.matched)}"
            if f.symbols and confidence != "low":
                line += f"|symbols={','.join(f.symbols)}"
            lines.append(line)
        for t in related_tests:
            lines.append(f"test={t.path}|score={t.score}|match={','.join(t.matched)}")
        for ref in used_by:
            lines.append(f"used_by={ref.path}|names={','.join(ref.names)}|refs={ref.count}")
        if unknown:
            lines.append(
                f"not_found_in_code={','.join(unknown)} (search with identifier-style words)"
            )
        if require_approval:
            lines.append("require_approval=true|plan_required_if_files>=3")
        if checks:
            lines.append(
                "before_finishing=run `emb1c check` and `emb1c done` if a plan is active"
            )
        sections = ["\n".join(lines)]

        if rules:
            sections.append("## RULES\n" + "\n".join(f"- {r}" for r in rules))
        for ctx in contexts:
            warn = "" if ctx.status == "OK" else f" [WARNING: {ctx.status}]"
            body = bodies.get(ctx.topic, "")
            sections.append(f"## CONTEXT: {ctx.topic}{warn}\n{ctx.summary}\n{body}".strip())

        assembled: list[str] = []
        used = 0
        truncated = False
        for section in sections:
            cost = estimate_tokens(section)
            if not assembled or used + cost <= budget:
                assembled.append(section)
                used += cost
                continue
            remaining = budget - used
            if remaining >= MIN_SECTION_TOKENS:
                assembled.append(truncate_to_tokens(section, remaining))
                used = budget
            truncated = True

        content = "\n\n".join(assembled)
        return content, estimate_tokens(content), truncated
