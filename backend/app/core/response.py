from typing import Any, Generic, TypeVar

from fastapi import Request
from pydantic import BaseModel, Field

T = TypeVar("T")


class ApiEnvelope(BaseModel, Generic[T]):
    code: int = 0
    message: str = "success"
    data: T
    request_id: str = Field(..., description="Request trace identifier")
    trace_id: str = Field(default="", description="Distributed trace identifier")


class PageData(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    page_size: int = 20


def request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "req_unknown")


def trace_id(request: Request) -> str:
    return getattr(request.state, "trace_id", request_id(request))


def success(request: Request, data: T, message: str = "success") -> ApiEnvelope[T]:
    return ApiEnvelope(
        code=0,
        message=message,
        data=data,
        request_id=request_id(request),
        trace_id=trace_id(request),
    )


def error_payload(request: Request, code: int, message: str, detail: Any = None) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "detail": detail or {},
        "request_id": request_id(request),
        "trace_id": trace_id(request),
    }
