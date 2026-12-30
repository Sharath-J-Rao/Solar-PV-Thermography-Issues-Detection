"""Lightweight FastAPI-free router & exception shims for headless worker and pure-Python test execution."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class HeadlessRoute:
    """Minimal Starlette/FastAPI-compatible route descriptor exposing ``path``, ``methods``, and ``endpoint``."""

    path: str
    methods: set[str]
    endpoint: Callable[..., Any]


class HeadlessHTTPException(Exception):
    """Minimal FastAPI ``HTTPException`` equivalent for headless execution."""

    def __init__(self, status_code: int, detail: str = "") -> None:
        """Initialize headless HTTP error with status_code and detail."""
        super().__init__(detail)
        self.status_code = int(status_code)
        self.detail = str(detail)


def headless_param(default: Any = None, **_kwargs: Any) -> Any:
    """Return the default value for ``Body(...)`` or ``Query(...)`` in headless environments."""
    return default


class HeadlessAPIRouter:
    """Minimal ``APIRouter`` replacement supporting decorator registration and ``router.routes`` inspection."""

    def __init__(self, *, prefix: str = "", tags: list[str] | None = None, **_kwargs: Any) -> None:
        """Initialize router prefix, tags, and route table."""
        self.prefix = str(prefix or "").rstrip("/")
        self.tags = list(tags or [])
        self.routes: list[HeadlessRoute] = []

    def _full_path(self, path: str) -> str:
        rel = str(path or "")
        if self.prefix and not rel.startswith(self.prefix):
            return f"{self.prefix}/{rel.lstrip('/')}" if rel else self.prefix
        return rel

    def add_api_route(self, path: str, endpoint: Callable[..., Any], *, methods: list[str] | None = None, **_kw: Any) -> None:
        """Register an endpoint programmatically."""
        mset = {str(m).upper() for m in (methods or ["GET"])}
        self.routes.append(HeadlessRoute(path=self._full_path(path), methods=mset, endpoint=endpoint))

    def _decorator(self, method: str, path: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def _wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.add_api_route(path, fn, methods=[method])
            return fn
        return _wrap

    def get(self, path: str, **_kw: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a GET route."""
        return self._decorator("GET", path)

    def post(self, path: str, **_kw: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a POST route."""
        return self._decorator("POST", path)

    def put(self, path: str, **_kw: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a PUT route."""
        return self._decorator("PUT", path)

    def patch(self, path: str, **_kw: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a PATCH route."""
        return self._decorator("PATCH", path)

    def delete(self, path: str, **_kw: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a DELETE route."""
        return self._decorator("DELETE", path)
