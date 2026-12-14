"""Detection review, editing, lineage and missed-issue endpoints."""
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException

from ..store import SQLiteStore, StoreError
from ..schemas import ReviewDecisionRequest, DetectionEditRequest, ReviewedMissedIssueRequest


def save_reviewed_missed_issue(store: SQLiteStore, app_home: Path, job_id: str, request: ReviewedMissedIssueRequest) -> dict[str, Any]:
    """Save an existing manually drawn OBB as a separate training-only sample."""
    from ..config import canonical_class_entries, canonical_class_taxonomy
    from ..annotation import AnnotationError as ReviewDatasetError, export_reviewed_missed_issue

    try:
        # Only IDs created by the existing Detect & Review Draw Box tool are accepted.
        if not request.annotation_id.startswith("man-"):
            raise ValueError("Select a manually drawn missed-issue box. Existing model detections are not duplicated into this dataset.")
        job = store.get_job_summary(job_id)
        if job is None or job.get("kind") != "inference" or job.get("status") != "completed":
            raise ValueError("Run inference to completion before saving missed issues to the training dataset.")
        source = Path(request.asset_path).expanduser().resolve(strict=True)
        result = job.get("result") or {}
        source_asset = None
        for item in result.get("assets") or []:
            try:
                if Path(str(item.get("asset_path", ""))).expanduser().resolve(strict=True) == source:
                    source_asset = item
                    break
            except (OSError, RuntimeError):
                continue
        if source_asset is None:
            raise ValueError("The selected image does not belong to this inference result.")
        if source_asset.get("coordinate_space") not in {"image_pixels", "georeferenced"}:
            raise ValueError("The selected asset does not have a supported source-image coordinate space.")
        width, height = int(source_asset.get("width") or 0), int(source_asset.get("height") or 0)
        if width < 1 or height < 1:
            raise ValueError("The selected image dimensions are unavailable.")
        context = store.get_review_asset_context(job_id, source)
        entries = sorted(canonical_class_entries(), key=lambda item: int(item["model_index"]))
        class_item = next((item for item in entries if int(item["model_index"]) == request.class_index), None)
        if class_item is None:
            raise ValueError("The selected class is not part of the canonical 41-class taxonomy.")

        output_root = app_home / "reviewed_missed_issues" / context["project_id"]
        saved = export_reviewed_missed_issue(
            asset_path=source, polygon=request.polygon,
            class_id=int(class_item["class_id"]), class_index=request.class_index,
            output_root=output_root, annotation_id=request.annotation_id,
            project_id=context["project_id"], job_id=job_id, taxonomy=canonical_class_taxonomy(),
        )
        taxonomy = canonical_class_taxonomy()
        dataset_id = store.register_dataset(
            context["project_id"], "Reviewed Missed Issues", output_root,
            taxonomy_profile=taxonomy["name"],
            summary={"kind": "reviewed_missed_issues", "training_only": True,
                     "class_count": 41, "sample_count": saved["sample_count"],
                     "taxonomy_hash": taxonomy["hash"]},
        )
        record = store.record_reviewed_missed_issue(
            job_id=job_id, asset_id=context["asset_id"], dataset_id=dataset_id,
            annotation_id=request.annotation_id, model_index=request.class_index,
            class_id=int(class_item["class_id"]), class_name=str(class_item["name"]),
            class_display_name=str(class_item["display_name"]), polygon=request.polygon,
            coordinate_space=str(source_asset.get("coordinate_space")), width=width, height=height,
            sample_image_path=saved["image_path"], sample_label_path=saved["label_path"],
            notes=request.notes,
        )
        return {**saved, **record, "dataset_path": str(output_root),
                "dataset_yaml": saved["dataset_yaml"], "sample_count": saved["sample_count"],
                "active_class_indices": [request.class_index],
                "training_only": True, "taxonomy_profile": taxonomy["name"]}
    except (ReviewDatasetError, StoreError, OSError, ValueError, StopIteration) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



def edit_detection_action(
    store: SQLiteStore, job_id: str, detection_id: str, request: DetectionEditRequest,
    refresh_detection_module_association: Callable[[str, str], Any],
) -> dict[str, Any]:
    """Share the authoritative class/OBB edit path between REST and Co-Pilot actions."""
    from ..config import load_class_map

    class_map = load_class_map()
    class_entry = class_map.model_by_index.get(int(request.class_index))
    if class_entry is None:
        raise HTTPException(status_code=422, detail="The selected class is not in the canonical 41-class taxonomy.")
    try:
        result = store.edit_detection_geometry_and_class(
            job_id=job_id,
            detection_id=detection_id,
            asset_path=request.asset_path,
            class_index=int(request.class_index),
            class_id=int(class_entry["class_id"]),
            class_name=str(class_entry["name"]),
            class_display_name=str(class_entry["display_name"]),
            polygon=request.polygon,
        )
        association = refresh_detection_module_association(job_id, detection_id)
        if association is not None:
            result["module_id"] = association.get("module_id")
            result["module_association"] = association
        return result
    except StoreError as exc:
        message = str(exc)
        status_code = 404 if message.startswith("Unknown detection") else 422
        raise HTTPException(status_code=status_code, detail=message) from exc



def build_actions_router(*, store: SQLiteStore, app_home: Path,
                         refresh_detection_module_association: Callable[[str, str], Any]) -> APIRouter:
    """Reuse the authoritative store and module-association updater."""
    router = APIRouter()

    @router.post("/api/v1/detections/{detection_id}/review")
    def review_detection(detection_id: str, request: ReviewDecisionRequest) -> dict[str, Any]:
        try:
            return store.review_detection(detection_id, request.model_dump())
        except StoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/v1/detections/{detection_id}/exclude")
    def exclude_detection(detection_id: str) -> dict[str, Any]:
        """Exclude a false detection from normal review exports without deleting its history."""
        try:
            return store.set_detection_excluded(detection_id, True)
        except StoreError as exc:
            raise HTTPException(status_code=404 if str(exc).startswith("Unknown detection") else 422, detail=str(exc)) from exc

    @router.post("/api/v1/detections/{detection_id}/undo")
    def undo_detection_action(detection_id: str) -> dict[str, Any]:
        """Restore the last review, exclusion, class or OBB action for one detection."""
        try:
            context = store.get_detection_inference_context(detection_id)
            result = store.undo_last_detection_action(detection_id)
            restored = result.get("restored") or {}
            if restored.get("class_index") is not None:
                from ..config import load_class_map
                entry = load_class_map().model_by_index.get(int(restored["class_index"]))
                if entry:
                    restored["class_name"] = entry["name"]
                    restored["class_display_name"] = entry["display_name"]
                    result["restored"] = restored
            if context:
                association = refresh_detection_module_association(context["job_id"], detection_id)
                if association is not None:
                    result["module_id"] = association.get("module_id")
                    result["module_association"] = association
            return result
        except StoreError as exc:
            message = str(exc)
            raise HTTPException(status_code=404 if message.startswith("Unknown detection") else 422, detail=message) from exc

    @router.post("/api/v1/detect/{job_id}/detections/{detection_id}/edit")
    def edit_detection(job_id: str, detection_id: str, request: DetectionEditRequest) -> dict[str, Any]:
        """Persist class reclassification and OBB geometry edits for one source image."""
        return edit_detection_action(store, job_id, detection_id, request, refresh_detection_module_association)

    @router.get("/api/v1/runs/{run_id}/lineage")
    def get_run_lineage(run_id: str) -> dict[str, Any]:
        lineage = store.get_run_lineage(run_id)
        if lineage is None:
            raise HTTPException(status_code=404, detail="Run not found.")
        return lineage

    @router.post("/api/v1/detect/{job_id}/reviewed-missed-issues")
    def add_reviewed_missed_issue(job_id: str, request: ReviewedMissedIssueRequest) -> dict[str, Any]:
        return save_reviewed_missed_issue(store, app_home, job_id, request)

    return router
