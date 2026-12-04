from __future__ import annotations

from dataclasses import dataclass

from emb1c.application.brief_service import BriefService
from emb1c.application.context_service import ContextService
from emb1c.application.hook_service import HookService
from emb1c.application.pack_service import PackService
from emb1c.application.plan_service import PlanService
from emb1c.application.workspace_service import WorkspaceService
from emb1c.infrastructure.agent_configs import AgentHookInstaller
from emb1c.infrastructure.agents_sync import AgentsMdSyncWriter
from emb1c.infrastructure.code_scanner import LocalCodeScanner
from emb1c.infrastructure.fs_store import FileSystemStore
from emb1c.infrastructure.git_runner import ShellCommandRunner, SubprocessGitInspector
from emb1c.infrastructure.hashing import Sha256FileHasher
from emb1c.infrastructure.hook_store import FileHookStateStore
from emb1c.infrastructure.indexer import LocalSourceIndexer
from emb1c.infrastructure.references import LocalReferenceFinder


@dataclass(frozen=True)
class AppContainer:
    workspace: WorkspaceService
    context: ContextService
    plan: PlanService
    pack: PackService
    brief: BriefService
    hook: HookService


def build_container() -> AppContainer:
    fs_store = FileSystemStore()
    hasher = Sha256FileHasher()
    scanner = LocalCodeScanner()
    git = SubprocessGitInspector()
    runner = ShellCommandRunner()
    sync_writer = AgentsMdSyncWriter()

    context_service = ContextService(workspace=fs_store, contexts=fs_store, hasher=hasher)
    plan_service = PlanService(
        workspace=fs_store,
        plans=fs_store,
        git=git,
        runner=runner,
        contexts=context_service,
    )
    pack_service = PackService(
        workspace=fs_store,
        plans=fs_store,
        contexts=fs_store,
        rules=fs_store,
        scanner=scanner,
        context_service=context_service,
    )
    brief_service = BriefService(
        workspace=fs_store,
        indexer=LocalSourceIndexer(),
        index_store=fs_store,
        contexts=fs_store,
        rules=fs_store,
        context_service=context_service,
        references=LocalReferenceFinder(),
        git=git,
    )
    hook_service = HookService(
        workspace=fs_store,
        plans=fs_store,
        index_store=fs_store,
        contexts=context_service,
        brief=brief_service,
        state=FileHookStateStore(),
        rules=fs_store,
    )
    workspace_service = WorkspaceService(
        workspace=fs_store,
        rules=fs_store,
        scanner=scanner,
        sync_writer=sync_writer,
        hook_installer=AgentHookInstaller(),
    )

    return AppContainer(
        workspace=workspace_service,
        context=context_service,
        plan=plan_service,
        pack=pack_service,
        brief=brief_service,
        hook=hook_service,
    )
