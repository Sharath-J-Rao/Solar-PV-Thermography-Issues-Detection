"""Routes for the in-app VLM Fine-Tuning & Local Ollama Domain-Model Studio."""
from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ..schemas import VLMOllamaBuildRequest, VLMTrainConfigRequest
from ..vlm_trainer import VLMTrainerError, VLMTrainingManager


def build_vlm_training_router(manager: VLMTrainingManager) -> APIRouter:
    """Execute build vlm training router."""
    router = APIRouter(tags=["vlm_training"])

    @router.get("/api/v1/train/vlm/status")
    def get_vlm_training_status(
        project_id: str | None = Query(default=None, max_length=128),
        scope_job_id: str | None = Query(default=None, max_length=128),
    ) -> dict[str, Any]:
        try:
            return manager.get_status(project_id=project_id, scope_job_id=scope_job_id)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/prepare")
    def prepare_vlm_training_workspace(request: VLMTrainConfigRequest) -> dict[str, Any]:
        try:
            return manager.prepare_workspace(request.model_dump())
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/prepare-from-yolo")
    def prepare_vlm_dataset_from_yolo(payload: dict[str, Any]) -> dict[str, Any]:
        """Convert YOLO-OBB dataset annotations into class-balanced VLM training crops + ShareGPT JSONL."""
        from ..mcp_vlm_eval import prepare_vlm_dataset_from_yolo_obb
        from ..filesystem import reject_linked_path_components, resolve_within_root
        doc = payload if isinstance(payload, dict) else {}
        src_path = str(doc.get("yolo_dataset_path") or doc.get("dataset_path") or "").strip()
        if not src_path:
            raise HTTPException(status_code=422, detail="Provide yolo_dataset_path.")
        if getattr(manager, "hosted_data_root", None) is not None:
            try:
                rp = Path(src_path).expanduser()
                reject_linked_path_components(manager.hosted_data_root, rp, label="YOLO dataset")
                src_path = str(resolve_within_root(manager.hosted_data_root, rp, label="YOLO dataset", must_exist=True))
            except Exception as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        out_dir = str(doc.get("output_dir") or "").strip()
        if not out_dir:
            out_dir = str(manager.app_home / "vlm_sft_packages" / f"yolo_vlm_{Path(src_path).stem}")
        if getattr(manager, "hosted_data_root", None) is not None:
            try:
                allowed_root = manager.app_home / "vlm_sft_packages"
                reject_linked_path_components(allowed_root, Path(out_dir), label="VLM dataset output")
                out_dir = str(resolve_within_root(allowed_root, out_dir, label="VLM dataset output", must_exist=False))
            except Exception as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        try:
            return prepare_vlm_dataset_from_yolo_obb(
                src_path,
                out_dir,
                max_samples_per_class=int(doc.get("max_samples_per_class", 0)),
                crop_padding=float(doc.get("crop_padding", 0.25)),
                image_max_side=int(doc.get("image_max_side", 512)),
                seed=int(doc.get("seed", 42)),
            )
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/evaluate")
    def evaluate_vlm_or_yolo_model(payload: dict[str, Any]) -> dict[str, Any]:
        """Evaluate held-out VLM workspace unseen sites or explicit prediction/ground_truth lists."""
        from ..mcp_vlm_eval import evaluate_model_predictions
        doc = payload if isinstance(payload, dict) else {}
        if doc.get("mode") == "known_site_temporal":
            try:
                return manager.evaluate_known_site_temporal_memory(doc)
            except VLMTrainerError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        if bool(doc.get("evaluate_workspace")) or (doc.get("ground_truth") is None and (doc.get("workspace_name") or doc.get("workspace_dir") or doc.get("mode") == "heldout_workspace")):
            try:
                return manager.evaluate_heldout_workspace(doc)
            except VLMTrainerError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        preds = doc.get("predictions")
        gts = doc.get("ground_truth")
        if not isinstance(preds, list) or not isinstance(gts, list):
            raise HTTPException(status_code=422, detail="Provide 'predictions' and 'ground_truth' lists, or set 'evaluate_workspace': true.")
        return evaluate_model_predictions(
            preds,
            gts,
            latency_ms_samples=doc.get("latency_ms_samples") if isinstance(doc.get("latency_ms_samples"), list) else None,
            peak_vram_mb=doc.get("peak_vram_mb"),
        )

    @router.post("/api/v1/train/vlm/evaluate-managed")
    def start_managed_evaluation(payload: dict[str, Any]) -> dict[str, Any]:
        """Launch a private local candidate evaluator, returning its durable job ID immediately."""
        from ..vlm_candidate_runtime import start_candidate_evaluation
        try:
            name = str(payload.get("workspace_name") or "")
            if not name:
                name = manager._resolve_target_vlm_workspace().name
            return start_candidate_evaluation(manager, name, float(payload.get("min_accuracy", 0.75)))
        except (VLMTrainerError, ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/train/vlm/evaluate-managed/{job_id}")
    def managed_evaluation_status(job_id: str) -> dict[str, Any]:
        """Return progress and the durable report for an actual managed evaluation."""
        import re
        if manager.hosted_mode or not re.fullmatch(r"vlm-eval-[0-9a-f]{10}", job_id):
            raise HTTPException(status_code=404, detail="Candidate evaluation not found.")
        job = manager.store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Candidate evaluation not found.")
        with manager._lock:
            progress = manager._state.get("evaluation_progress") if manager._state.get("job_id") == job_id else None
        return {"job_id": job_id, "status": job.get("status"), "message": job.get("message"), "progress": progress, "result": job.get("result")}

    @router.get("/api/v1/train/vlm/registry")
    def get_vlm_model_registry() -> dict[str, Any]:
        return manager.get_deployment_registry()

    @router.post("/api/v1/train/vlm/promote")
    def promote_fine_tuned_vlm_model(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            return manager.promote_trained_model(payload if isinstance(payload, dict) else {})
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/rollback")
    def rollback_previous_vlm_model() -> dict[str, Any]:
        try:
            return manager.rollback_previous_model()
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/start")
    def start_vlm_lora_training(request: VLMTrainConfigRequest) -> dict[str, Any]:
        try:
            return manager.start_lora_training(request.model_dump())
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/resume")
    def resume_interrupted_vlm_training() -> dict[str, Any]:
        try:
            return manager.start_lora_training({"resume_previous": True})
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/build-ollama")
    def build_vlm_ollama_domain_model(request: VLMOllamaBuildRequest) -> dict[str, Any]:
        try:
            return manager.build_ollama_domain_model(request.model_dump())
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/cancel")
    def cancel_vlm_lora_training() -> dict[str, Any]:
        return manager.cancel()

    @router.post("/api/v1/train/vlm/install-deps")
    def install_vlm_lora_deps() -> dict[str, Any]:
        try:
            return manager.install_lora_dependencies()
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/train/vlm/learning-insights")
    def get_vlm_learning_insights(
        project_id: str | None = Query(default=None, max_length=128),
        scope_job_id: str | None = Query(default=None, max_length=128),
    ) -> dict[str, Any]:
        try:
            return manager.get_learning_insights(project_id=project_id, scope_job_id=scope_job_id)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


    @router.get("/api/v1/train/vlm/log", response_model=None)
    def download_vlm_training_log(workspace_name: str | None = Query(default=None, max_length=160)):
        import re as _re
        from fastapi.responses import Response
        from ..filesystem import PathBoundaryError, is_regular_nonsymlink_file, resolve_within_root

        st = manager.get_status()
        ws_candidates = []
        vlm_base_root = (manager.app_home / "models" / "vlm_lora").resolve()
        if (
            workspace_name
            and workspace_name not in {".", ".."}
            and ".." not in workspace_name
            and Path(workspace_name).name == workspace_name
            and _re.fullmatch(r"[A-Za-z0-9._:-]{1,160}", workspace_name)
        ):
            try:
                ws_candidates.append(resolve_within_root(vlm_base_root, workspace_name, label="VLM log workspace", must_exist=True))
            except (PathBoundaryError, OSError, ValueError):
                raise HTTPException(status_code=422, detail="Invalid VLM workspace name.")
        if st.get("workspace_dir"):
            ws_candidates.append(Path(str(st["workspace_dir"])))
        vlm_root = manager.app_home / "models" / "vlm_lora"
        if vlm_root.is_dir():
            ws_candidates.extend(sorted((d for d in vlm_root.iterdir() if d.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)[:6])
        for ws in ws_candidates:
            for lf in ("vlm_training.log", "ollama_build.log"):
                cand = ws / lf
                if is_regular_nonsymlink_file(cand):
                    return Response(
                        content=cand.read_bytes(),
                        media_type="text/plain; charset=utf-8",
                        headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{ws.name}_{lf}"'},
                    )
        dep_log = manager.app_home / "logs" / "vlm_lora_dependencies_install.log"
        if is_regular_nonsymlink_file(dep_log):
            return Response(
                content=dep_log.read_bytes(),
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="vlm_lora_dependencies_install.log"'},
            )
        mem_lines = "\n".join(st.get("logs") or []) or f"VLM Studio Status: {st.get('status')} — {st.get('message')}"
        return Response(
            content=(mem_lines + "\n").encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="vlm_studio.log"'},
        )

    @router.get("/api/v1/train/vlm/download-file", response_model=None)
    def download_vlm_workspace_artifact(
        file_kind: str = Query(..., pattern="^(sft_jsonl|heldout_eval_jsonl|openai_jsonl|train_yaml|merge_yaml|unsloth_py|llamafactory_py|modelfile|rag_kb|dataset_info|corpus_report|eval_report|site_split|workspace_zip)$"),
        workspace_name: str | None = Query(default=None, max_length=160),
    ):
        import tempfile
        import zipfile
        from fastapi.responses import FileResponse
        from starlette.background import BackgroundTask
        from ..filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file, resolve_within_root

        vlm_root = (manager.app_home / "models" / "vlm_lora").resolve()
        ws_dir: Path | None = None
        if workspace_name:
            if Path(workspace_name).name != workspace_name:
                raise HTTPException(status_code=422, detail="Invalid VLM workspace name.")
            ws_dir = resolve_within_root(vlm_root, workspace_name, label="VLM workspace", must_exist=True)
        else:
            st = manager.get_status()
            if st.get("workspace_dir") and Path(str(st["workspace_dir"])).is_dir():
                cand_ws = Path(str(st["workspace_dir"])).resolve()
                if manager.hosted_data_root is not None:
                    cand_ws = resolve_within_root(manager.hosted_data_root.resolve(), cand_ws, label="VLM workspace", must_exist=True)
                ws_dir = cand_ws
            elif vlm_root.is_dir():
                dirs = sorted((d for d in vlm_root.iterdir() if d.is_dir() and not is_link_or_reparse_point(d)), key=lambda p: p.stat().st_mtime, reverse=True)
                if dirs:
                    ws_dir = dirs[0]
        if ws_dir is None or not ws_dir.is_dir():
            raise HTTPException(status_code=404, detail="No prepared VLM workspace found yet. Click 'Prepare SFT Workspace on Disk' first.")

        if file_kind == "workspace_zip":
            tmp_d = Path(tempfile.mkdtemp(prefix="solarpv_vlm_ws_"))
            z_out = tmp_d / f"{ws_dir.name}_bundle.zip"
            with zipfile.ZipFile(z_out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                for item in sorted(ws_dir.rglob("*")):
                    if is_regular_nonsymlink_file(item) and item.stat().st_size <= 512 * 1024 * 1024:
                        zf.write(item, f"{ws_dir.name}/{item.relative_to(ws_dir).as_posix()}")
            return FileResponse(
                z_out, media_type="application/zip", filename=z_out.name,
                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
                background=BackgroundTask(lambda d=tmp_d: shutil.rmtree(d, ignore_errors=True)),
            )

        file_map = {
            "sft_jsonl": ("qwen3_vl_sharegpt_sft.jsonl", "qwen2_5_vl_sharegpt_sft.jsonl"),
            "heldout_eval_jsonl": ("heldout_site_eval.jsonl",),
            "openai_jsonl": ("openai_vision_finetune.jsonl",),
            "train_yaml": ("train_qwen3vl_lora.yaml", "train_qwen25vl_lora.yaml"),
            "merge_yaml": ("merge_qwen3vl_lora.yaml", "merge_qwen25vl_lora.yaml"),
            "unsloth_py": ("train_unsloth_qwen3vl_lora.py",),
            "llamafactory_py": ("train_vlm_lora.py",),
            "modelfile": ("Modelfile.ollama",),
            "rag_kb": ("rag_knowledge_base.json",),
            "dataset_info": ("dataset_info.json",),
            "corpus_report": ("consolidated_corpus_report.json",),
            "eval_report": ("evaluation_report.json",),
            "site_split": ("site_split.json",),
        }
        for cand_name in file_map[file_kind]:
            fp = ws_dir / cand_name
            if is_regular_nonsymlink_file(fp):
                return FileResponse(fp, filename=f"{ws_dir.name}_{cand_name}", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        raise HTTPException(status_code=404, detail=f"Artifact '{file_kind}' was not found in VLM workspace {ws_dir.name}.")

    @router.get("/api/v1/vlm/sft-packages/download", response_model=None)
    def download_saved_vlm_sft_package(file_name: str = Query(..., min_length=3, max_length=220)):
        from fastapi.responses import FileResponse
        from ..filesystem import is_regular_nonsymlink_file, resolve_within_root

        if Path(file_name).name != file_name or not file_name.lower().endswith(".zip"):
            raise HTTPException(status_code=422, detail="Valid SFT package .zip file_name is required.")
        pkg_root = manager.app_home / "vlm_sft_packages"
        if pkg_root.is_dir():
            for proj_dir in pkg_root.iterdir():
                if proj_dir.is_dir():
                    cand = resolve_within_root(proj_dir.resolve(), file_name, label="SFT package ZIP", must_exist=False)
                    if is_regular_nonsymlink_file(cand):
                        return FileResponse(cand, media_type="application/zip", filename=cand.name, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        raise HTTPException(status_code=404, detail=f"Saved SFT package not found: {file_name}")

    return router
