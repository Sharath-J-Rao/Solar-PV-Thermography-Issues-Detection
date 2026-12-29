"""Auth-identity and cloud object storage API routes."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from typing import Any
from ..auth import tenant_allows_storage_uri
from ..filesystem import PathBoundaryError
from ..object_storage import ObjectStorageError, get_storage_backend, parse_object_uri


class ObjectHeadRequest(BaseModel):
    """Validated request/response schema for object head request."""
    uri: str = Field(min_length=1, max_length=2048)


class ObjectPresignRequest(BaseModel):
    """Validated request/response schema for object presign request."""
    uri: str = Field(min_length=1, max_length=2048)
    method: Literal["GET", "PUT"] = "GET"
    expires_seconds: int = Field(default=3600, ge=60, le=604800)


def build_storage_router(*, app_home: Path, hosted_data_root: Path | None, store: Any = None) -> APIRouter:
    """Create auth-identity and object-storage inspection/presign routes."""
    router = APIRouter()
    local_root = hosted_data_root if hosted_data_root is not None else app_home

    @router.get("/api/v1/auth/me")
    def get_current_principal(request: Request) -> dict[str, object]:
        principal = getattr(request.state, "principal", None)
        if principal is None:
            return {
                "subject": "desktop-local",
                "role": "admin",
                "tenant_id": "default",
                "auth_method": "desktop",
            }
        return {
            "subject": principal.subject,
            "role": principal.role,
            "tenant_id": principal.tenant_id,
            "auth_method": principal.auth_method,
        }

    @router.post("/api/v1/storage/head")
    def head_object(payload: ObjectHeadRequest, request: Request) -> dict[str, object]:
        try:
            location = parse_object_uri(payload.uri)
            if hosted_data_root is not None:
                principal = getattr(getattr(request, "state", None), "principal", None)
                t_ok, t_err = tenant_allows_storage_uri(principal, location, store=store)
                if not t_ok:
                    raise HTTPException(status_code=403, detail=t_err or "Storage URI belongs to a different tenant.")
            backend = get_storage_backend(location, local_root=local_root)
            return backend.head(location)
        except HTTPException:
            raise
        except (ObjectStorageError, PathBoundaryError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/storage/presign")
    def presign_object(payload: ObjectPresignRequest, request: Request) -> dict[str, object]:
        try:
            location = parse_object_uri(payload.uri)
            if hosted_data_root is not None:
                principal = getattr(getattr(request, "state", None), "principal", None)
                t_ok, t_err = tenant_allows_storage_uri(principal, location, store=store)
                if not t_ok:
                    raise HTTPException(status_code=403, detail=t_err or "Storage URI belongs to a different tenant.")
            backend = get_storage_backend(location, local_root=local_root)
            url = backend.presign_url(
                location,
                method=payload.method,
                expires_seconds=payload.expires_seconds,
            )
            return {
                "scheme": location.scheme,
                "method": payload.method,
                "expires_seconds": payload.expires_seconds,
                "url": url,
            }
        except HTTPException:
            raise
        except (ObjectStorageError, PathBoundaryError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
