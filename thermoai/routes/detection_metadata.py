"""Read-only canonical detection metadata and advisory guidance."""
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query


def build_router() -> APIRouter:
    """Register metadata endpoints without loading inference models."""
    router = APIRouter()

    @router.get("/api/v1/detection/classes")
    def detection_classes(weights_path: str | None = Query(default=None, max_length=2048)) -> dict[str, Any]:
        """Return canonical class metadata without loading model weights."""
        from ..config import load_class_map

        if weights_path:
            weights = Path(weights_path).expanduser()
            if not weights.is_file():
                raise HTTPException(status_code=404, detail=f"Model weights were not found: {weights}")
        cmap = load_class_map()
        return {"classes": [{"index": i, "name": c["name"],
                             "display_name": c["display_name"],
                             "class_id": c["class_id"], "group": c.get("group", "issues"),
                             "color": c.get("color", "#f97316")}
                            for i, c in sorted(cmap.model_by_index.items())]}

    @router.get("/api/v1/defect-guidance")
    def defect_guidance_endpoint(
        module_type: str = Query(..., min_length=1, max_length=40),
        class_name: str = Query(..., min_length=1, max_length=80),
    ) -> dict[str, Any]:
        """Return PDF-derived advisory guidance; never changes detector output or labels."""
        from ..config import load_class_map
        from ..defect_reference import get_defect_guidance
        from ..module_types import normalize_module_type
        try:
            normalized_type = normalize_module_type(module_type)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        canonical_name = str(class_name).strip().casefold()
        class_map = load_class_map()
        if canonical_name not in class_map.model_index_by_name:
            raise HTTPException(status_code=422, detail=f"Unknown canonical detector class: {class_name}")
        guidance = get_defect_guidance(normalized_type, canonical_name)
        if guidance:
            parts = [str(guidance.get(k) or "").strip() for k in ("summary", "description", "field_action", "recommended_action", "note", "message")]
            merged_txt = " — ".join(p for p in parts if p)
            if merged_txt and "guidance" not in guidance:
                guidance = {**guidance, "guidance": merged_txt}
            return guidance
        msg = "No technology-specific field guidance is defined for this class."
        return {
            "available": False, "module_type": normalized_type,
            "class_name": canonical_name,
            "message": msg,
            "guidance": msg,
        }

    return router
