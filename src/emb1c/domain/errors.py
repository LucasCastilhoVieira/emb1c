from __future__ import annotations


class Emb1cError(Exception):
    pass


class WorkspaceNotInitializedError(Emb1cError):
    pass


class ValidationError(Emb1cError):
    pass


class ResourceNotFoundError(Emb1cError):
    pass


class TaskConflictError(Emb1cError):
    pass


class LockTimeoutError(Emb1cError):
    pass


class ApprovalRequiredError(Emb1cError):
    pass


class QualityGateError(Emb1cError):
    def __init__(
        self,
        message: str,
        failed_checks: list[str] | None = None,
        out_of_scope_files: list[str] | None = None,
        reasons: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.failed_checks = failed_checks or []
        self.out_of_scope_files = out_of_scope_files or []
        self.reasons = reasons or []
