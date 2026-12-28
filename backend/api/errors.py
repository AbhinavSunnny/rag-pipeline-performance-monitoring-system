"""Stable API error envelope and error type for Step 3."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


@dataclass
class ApiError(Exception):
    status_code: int
    code: str
    message: str
    details: list[dict[str, Any]] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


def request_id_from(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None)
    return str(request_id) if request_id else ""


def error_envelope(request: Request, error: ApiError) -> dict[str, Any]:
    return {
        "error": {
            "code": error.code,
            "message": error.message,
            "details": error.details,
            "correlation_id": request_id_from(request),
        }
    }


def error_response(request: Request, error: ApiError) -> JSONResponse:
    headers = dict(error.headers)
    response = JSONResponse(
        status_code=error.status_code,
        content=error_envelope(request, error),
        headers=headers,
    )
    return response
