from __future__ import annotations

from pathlib import Path

from emb1c.application.context_service import ContextService
from emb1c.domain.entities import BriefContext, BriefFile, BriefResult
from emb1c.domain.ports import ContextStore, IndexStore, RuleStore, SourceIndexer, WorkspaceStore
from emb1c.domain.rules import estimate_tokens, match_rules_for_files, truncate_to_tokens
from emb1c.domain.search import Candidate, context_bonus_for, search, tokenize

MIN_SECTION_TOKENS = 40


class BriefService:
    def __init__(
        self,
        workspace: WorkspaceStore,
        indexer: SourceIndexer,
        index_store: IndexStore,
        contexts: ContextStore,
        rules: RuleStore,
        context_service: ContextService,
    ) -> None:
        self._workspace = workspace
        self._indexer = indexer
        self._index_store = index_store
        self._contexts = contexts
        self._rules = rules
        self._context_service = context_service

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
        outcome = search(index, task, limit=max_files, context_bonus=bonus)
        confidence = outcome.confidence
        candidates = outcome.candidates

        files = [self._to_brief_file(c) for c in candidates]
        paths = [c.path for c in candidates]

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
            confidence=confidence,
            files=files,
            unknown=outcome.unknown_terms,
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
        confidence: str,
        files: list[BriefFile],
        unknown: list[str],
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
        if unknown:
            lines.append(
                f"not_found_in_code={','.join(unknown)} (search with identifier-style words)"
            )
        if checks:
            lines.append("before_finishing=run `emb1c check` (project checks configured)")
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
