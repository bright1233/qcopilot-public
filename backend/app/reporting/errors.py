"""Shared report service errors."""

from __future__ import annotations


class ReportAgentError(RuntimeError):
    def __init__(self, message: str, *, status: str = "failed", code: str = "report_error") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
