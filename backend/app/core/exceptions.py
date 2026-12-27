from typing import Any


class AppError(Exception):
    def __init__(
        self, message: str, code: int = 40000, detail: Any = None, status_code: int = 400
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.detail = detail or {}
        self.status_code = status_code


class NotFoundError(AppError):
    def __init__(self, message: str = "resource not found", detail: Any = None) -> None:
        super().__init__(message, code=40400, detail=detail, status_code=404)


class AuthenticationError(AppError):
    def __init__(self, message: str = "authentication required", detail: Any = None) -> None:
        super().__init__(message, code=40100, detail=detail, status_code=401)


class PermissionDeniedError(AppError):
    def __init__(self, message: str = "permission denied", detail: Any = None) -> None:
        super().__init__(message, code=40300, detail=detail, status_code=403)


class ConflictError(AppError):
    def __init__(self, message: str = "resource state conflict", detail: Any = None) -> None:
        super().__init__(message, code=40900, detail=detail, status_code=409)


class ServiceUnavailableError(AppError):
    def __init__(self, message: str = "service unavailable", detail: Any = None) -> None:
        super().__init__(message, code=50300, detail=detail, status_code=503)
