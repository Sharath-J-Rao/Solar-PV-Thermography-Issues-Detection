# HelioRise 2.9.67.22 · Cycle 41

Audit in progress on codex/solar-pv-2.9.67.22. Local 2.9.67.21 superseded GitHub 8198e6a. Sync commit 1ba6c92 preserved the repository README structure and GitHub-only checks. Corrections 1496543 and 8e91d57. [CI](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/50568946645) and [security](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/50568946692) passed.

Windows Python 3.10 CPU suite passed 728 with 24 skipped, zero failed, 406 warnings. Rasterio emitted a Windows native diagnostic during initialization although raster checks and pytest finished successfully. Investigate that environment before deployment. Ruff and scoped mypy passed. Review displayed actual raster pixels in headless Chrome. High zoom and rapid site switching need separate verification.

Two real surveys produced 58 valid polygons, 63 tiles and 105 overlapping OBB labels. Training preparation split 50/13 with no shared file hashes. This does not measure spatial independence or accuracy. Known crops from three mosaics registered with SIFT within 0.012 px forward and rounded to zero reverse error. Independent drone frames require separate confirmation.

Local median timings on equal outputs were 884.4 to 2.526 ms for a 1024-square collar mask (five runs), 300.28 to 2.46 ms for 600 exact pairs (three runs, sequential lookup comparison). No GPU benchmark.

Next inspect thermoai/plugins/raw_frame_registration.py and the Review tile lifecycle in thermoai/web/index.html. Verify camera-frame registration, manual edits, zoom and reload on matching surveys. CUDA training, real inference, external delivery and two clean whole-application passes remain pending. Automated checks do not establish line-by-line coverage.

### HR-01 · Identity

Old titles and versions differed across the app, API, scripts and README. Aligned visible branding with HelioRise. Kept package, executable, storage and endpoint identifiers compatible. Verified the served title and version.

### HR-02 · UI config

The server depended on an exact version string. Replace the contents of the runtime script by ID. A missing tag now raises an explicit error. Tested hosted and desktop flags.

### HR-03 · FastAPI

An optional Request union made FastAPI treat the MCP request as a body. Use injected Request. Verified startup, OpenAPI and GET status.

### HR-04 · Pairing

Batch selected the first JSON when stems differed. Make Data and batch now share one-to-one exact, normalized and matching numbered block rules. Skip ambiguities and ignore metadata JSON. Real pairs and collision fixtures passed.

### HR-05 · GIS

Use the transformed four-corner footprint for rotated rasters. Include both source paths and CRS in the cache key. Publish atomically and report filtering errors. Tested separate masters and rotation.

### HR-06 · Feedback

Reject an explicitly mismatched asset. Use native four-connected flood fill with a tested Python fallback. Fetch exclusion rows in groups of 250. Validate crop manifests and registration before reporting hard negatives. Count active rows in SQL.

### HR-07 · Job state

Keep comparison in progress through persistence. Limit pre-completion edits to the internal comparison phase. Return failed status for comparison or archive errors and avoid success email on failure. Direct batch failure tests passed. GPU worker path pending.

### HR-08 · Editing

Serialize backup, save and clear through the same reentrant lock. Concurrent backup regression passed on Windows.

### HR-09 · Review

Remove silent 25-page truncation, reject stalled cursors, avoid overlapping polls and add the minimum temperature difference filter. Node exercised long pagination, failure and threshold boundaries.

### HR-10 · Advisor

Track approved training, dataset and detection jobs. Deduplicate pending clicks, clean up subscriptions and restore failed VLM attachments. Enforce inference-only mode for batch dataset actions. Node exercised retry and watcher cleanup.

### HR-11 · Thermal

An identity transform on an unreferenced companion was interpreted as world coordinates. Use the aligned proportional path for this case. Synthetic 59 C hotspot recovered. Alignment still requires co-registered input.

### HR-12 · VLM

Center native detail on a padded patch grid instead of stretching axes independently. Verified pixels and corrected the three-panel fixture to 384 plus 24 header pixels.

### HR-13 · Training

Synthetic sites reused identical image bytes. Made fixtures distinct while retaining leakage checks. No change to 41 classes, protected masks or CUDA requirements.

### HR-14 · Tests

Removed obsolete pre-React tests and inline DOM assumptions. Consolidated release checks, kept mixed backend assertions and added executable UI checks. Symlink creation skips only on Windows error 1314.

### HR-15 · Batch ZIP

Generate both batch archives from active persisted rows after comparison. Reopened an archive with a missed issue and verified CSV, GeoJSON, KML and manifest counts.

### HR-16 · Export

Reuse projected geometry for KML. Fail on missing spatial records. Count omitted optional images and share CSV formula neutralization. Restored GitHub-only CSV coverage with an arithmetic fixture.

### HR-17 · Distribution

Corrected stale builder labels and remaining console messages. Verified versioned source ZIP with clean runtime preflight. Windows EXE build pending.

### HR-18 · CI

Enable CI and security checks on the test branch. Code commit 8e91d57 passed both, including Docker, Windows, Linux, static gates and pinned runtime contracts. No release tag or main merge.

## Removed UI-only tests

- test_training_and_make_dataset_features_are_visible_in_ui
- test_metrics_tab_has_an_independent_active_job_poll_fallback
- test_ui_exposes_required_module_type_and_folder_dataset_mode
- test_ui_uses_sse_progress_with_a_compatibility_polling_fallback
- test_vlm_detection_ui_is_linked_to_selected_issue
- test_settings_ui_contains_application_folder_control
- test_ui_store_uses_persistent_cache_before_localstorage
- test_ui_exposes_live_hero_12h_filter_and_clear_controls
- test_ui_live_preparing_placeholder_and_replay_controls_present
- test_review_ui_submit_review_and_manual_export_dedup_guards_present
- test_ui_exposes_separate_standard_and_sequential_metrics_subtabs_and_stage_selector
- test_ui_exposes_save_all_and_missed_geojson_importer
- test_full_asset_canvas_loads_all_imported_geojson_boxes_beyond_100_page_limit
- test_detect_and_review_ui_exposes_zip_upload_controls
- test_p_draw_polygon_h_pan_shortcuts_and_missed_log_ui_wiring
- test_harvest_to_train_handoff_and_queue_open_on_canvas_ui_wiring
- test_helium_ui_design_system_resizable_docks_settings_search_and_svg_integrity
- test_ui_includes_focus_catalog_and_download_log_button
- test_ui_includes_vlm_auditor_and_model_upload_controls

The previous VLM text-only test also became an executable browser-function test.

## Local skips

- tests.test_yolo26_obb — collection skipped
- test_camera_pose_index_skips_linked_entries — Symlink creation is unavailable
- test_cog_rejects_symlink_source_before_resolving_it — symlinks are unavailable in this environment
- test_cog_rejects_symlink_destination_parent — symlinks are unavailable in this environment
- test_cog_rejects_dangling_symlink_destination — symlinks are unavailable in this environment
- test_nested_custom_cgroup_quota — Linux cgroup paths require POSIX path semantics
- test_retention_does_not_follow_linked_cache_ancestor — Directory symlinks unavailable
- test_backup_refuses_linked_managed_settings_file — Symlink creation is unavailable
- test_restore_refuses_linked_managed_settings_file — Symlink creation is unavailable
- test_support_bundle_omits_symlink_logs_and_rejects_linked_cache — Symlink creation is unavailable
- test_folder_supervision_snapshot_and_restore_handle_none_optimizer — could not import 'torch': No module named 'torch'
- test_label_routes_reject_symlinked_label_directory_outside_dataset — Symlink creation is unavailable on this platform
- test_label_cleanup_rejects_symlinked_backup_folder — Symlink creation is unavailable on this platform
- test_linked_pause_signal_fails_closed — Symlink creation is not available for this test account
- test_resume_checkpoint_deterministic_setting_is_read_without_following_symlink — Symlink creation is unavailable on this platform
- test_annotation_and_negative_samples_hosted_path_jails_reject_traversal_and_symlinks — Windows symlink privilege unavailable
- test_atomic_write_json_writes_cleanly_and_refuses_symlinks — Windows symlink privilege unavailable
- test_settings_store_fsync_roundtrip_and_symlink_rejection — Windows symlink privilege unavailable
- test_logging_handler_switch_gsd_sequence_sidecar_and_persistence_guards — Windows symlink privilege unavailable
- test_ci_security_workflow_and_email_delivery_hardening — Windows symlink privilege unavailable
- test_se_attention_hook_is_idempotent_when_other_pre_hooks_exist — could not import 'torch': No module named 'torch'
- test_terminate_process_tree_kills_worker_and_sigterm_ignoring_child — POSIX process-group assertions require POSIX signals
- test_process_tree_refuses_pid_when_creation_identity_does_not_match — POSIX process-group assertions require POSIX signals
- test_process_tree_rejects_invalid_and_self_pid — POSIX process-group assertions require POSIX signals

## Source changes against stale GitHub main

Added lines, removed lines and path include inherited local upgrades. Historical details are retained in CHANGELOG.md.

~~~
2	2	.github/workflows/ci.yml
2	2	.github/workflows/security.yml
5	0	BUILD_INFO_v2.9.67.22.json
3	3	Build_Windows_EXE.bat
75	0	CHANGELOG.md
63	63	HOSTED_DEPLOYMENT.md
3	3	Install_Advanced_Localization_Components.bat
6	6	Install_MCP_Components.bat
3	3	Install_Module_Vector_Components.bat
3	3	Install_ONNX_CUDA_Components.bat
3	3	Install_ONNX_DirectML_Components.bat
4	4	Install_Training_Components.bat
4	4	Install_VLM_LoRA_Components.bat
4	4	Launch_Solar_PV_Thermography_Detection_App.bat
5	5	README.md
3	9	STATUS.md
4	4	Start_Hosted_Docker.bat
2	2	Stop_Hosted_Docker.bat
4	4	Update_Hosted_Docker.bat
63	0	docs/AUDIT_HANDOVER.md
15	0	docs/MASTER_IMPLEMENTATION_REGISTER.md
44	44	docs/MCP_COPILOT.md
17	17	docs/README.md
40	40	docs/VLM_REVIEW.md
4	4	pyproject.toml
3	3	run_api.py
5	3	tests/test_api_workflows.py
2	2	tests/test_audit_pdf_followup.py
55	75	tests/test_detection_review_ui.py
6	15	tests/test_full_taxonomy_training.py
149	0	tests/test_heliorise.py
3	2	tests/test_hosted_mode.py
0	9	tests/test_installation_persistence_and_live_metrics.py
4	3	tests/test_mcp_server.py
0	24	tests/test_module_type_inference.py
50	74	tests/test_roadmap_high_value_features.py
0	3	tests/test_sequential_class_finetuning.py
0	13	tests/test_settings_persistence.py
0	17	tests/test_v2_9_10_run_history_and_live_ui.py
0	4	tests/test_v2_9_22_exe_and_audit_fixes.py
0	11	tests/test_v2_9_26_training_and_metrics_fixes.py
0	9	tests/test_v2_9_27_inference_review_export_fixes.py
0	4	tests/test_v2_9_28_vlm_labels_annotation_fixes.py
0	3	tests/test_v2_9_29_classwise_sync_and_mcp_fixes.py
0	12	tests/test_v2_9_30_separate_seq_metrics_and_pos_audit.py
0	5	tests/test_v2_9_31_default_nms_and_module_size_filter.py
0	13	tests/test_v2_9_32_save_all_and_missed_geojson.py
0	10	tests/test_v2_9_33_email_hosted_rbac_vlm_audit.py
8	2	tests/test_v2_9_35_cycle7_security_store_geo_audit.py
7	1	tests/test_v2_9_36_worker_index_grayscale_mcp_audit.py
0	21	tests/test_v2_9_37_hybrid_spanning_ui_vlm_rag_audit.py
0	10	tests/test_v2_9_39_detect_zip_upload_support.py
0	31	tests/test_v2_9_41_reflectance_qgis_vectors_geojson_and_api.py
0	15	tests/test_v2_9_42_detection_review_and_client_isolation.py
1	3	tests/test_v2_9_43_makedata_training_email_inspector_retention.py
0	8	tests/test_v2_9_44_detect_review_workflow_closure.py
0	2	tests/test_v2_9_45_copilot_vlm_mcp_uploads_workers_backup.py
7	3	tests/test_v2_9_46_launcher_docker_and_settings_durability.py
7	3	tests/test_v2_9_47_regression_and_utilities_closure.py
7	8	tests/test_v2_9_48_fast_startup_schemas_ci_affine_and_email.py
0	8	tests/test_v2_9_49_radiometry_adu_guard_and_detect_ui_layout.py
0	4	tests/test_v2_9_50_poly_thinfilm_consolidation_and_twomodule_split.py
0	18	tests/test_v2_9_51_poly_pan_raw_check_and_missed_diagnostics.py
0	22	tests/test_v2_9_52_batch_detect_geojson_and_settings_folder_map.py
0	2	tests/test_v2_9_53_module_sizes_standalone_vlm_and_sft_storage.py
0	3	tests/test_v2_9_54_thinfilm_cell_hot_pid_guard_and_cycle11_audit.py
0	29	tests/test_v2_9_55_uploads_shortcuts_and_cycle12_audit.py
0	20	tests/test_v2_9_56_kml_hosted_vlm_uploads_retention_and_rbac.py
2	13	tests/test_v2_9_57_1_hybrid_wiring_3panel_triage_and_harvest_ui.py
2	9	tests/test_v2_9_57_2_hardneg_png_geotiff_vlm_ollama_and_batch_hybrid.py
0	2	tests/test_v2_9_57_3_worker_tp_parity_purge_supervision_and_rag_backup.py
0	2	tests/test_v2_9_57_4_rest_copilot_mcp_parity_and_train_scan_chips.py
0	11	tests/test_v2_9_57_5_vlm_training_studio_ui_ollama_builder_and_qwen2vl_fix.py
1	7	tests/test_v2_9_57_autograde_hierarchy_multiview_and_vlm_strip.py
0	2	tests/test_v2_9_58_1_startup_and_symtable_scope_guard.py
0	2	tests/test_v2_9_58_final_e2e_audit_batch_feedback_vlm_and_grayscale.py
0	36	tests/test_v2_9_59_helium_ui_mandet_isolation_feedback_jail_and_retention.py
2	13	tests/test_v2_9_8_fixes.py
1	1	tests/test_v2_9_9_make_data_parallel.py
0	9	tests/test_vlm_auditor_and_model_upload.py
1	4	tests/test_vlm_review.py
79	11	tests/test_vlm_review_ui.py
32	35	tests/test_yolo26_obb.py
2	2	thermoai/__init__.py
19	1	thermoai/ai_copilot.py
263	13	thermoai/annotation.py
361	138	thermoai/api.py
4	0	thermoai/auth.py
284	94	thermoai/batch_detect_compare.py
235	66	thermoai/dataset_builder.py
13	1	thermoai/dataset_jobs.py
41	21	thermoai/export.py
4	4	thermoai/folder_map.py
39	5	thermoai/inference.py
131	11	thermoai/inference_job_runner.py
54	54	thermoai/labelinspector.py
260	51	thermoai/mcp_server.py
3	2	thermoai/missed_diagnostics.py
142	43	thermoai/missed_geojson_import.py
3	0	thermoai/radiometry.py
12	12	thermoai/routes/copilot_support.py
98	1	thermoai/routes/dataset_build.py
655	10	thermoai/routes/detection_actions.py
1	1	thermoai/routes/onnx_export.py
1	8	thermoai/routes/projects.py
26	2	thermoai/routes/raster_preview.py
124	30	thermoai/routes/system_integrations.py
1	1	thermoai/routes/training_metrics.py
3	3	thermoai/routes/vlm_training.py
7	3	thermoai/schemas.py
6	24	thermoai/settings.py
28	7	thermoai/store.py
83	24	thermoai/training.py
8	7	thermoai/ui.py
18	7	thermoai/vlm_review.py
58	21	thermoai/vlm_service.py
35	0	thermoai/vlm_trainer.py
1046	490	thermoai/web/index.html
41	13	thermoai/yolo26_obb.py
~~~

## Field verification supplement · 20 December 2026

This verification package retains application version 2.9.67.22. Only tests and documentation changed after 816c654. No user imagery, coordinates, project databases or model files were added.

### Original drone imagery

Sampled 12 evenly spaced frames out of 1,100. The registrar accepted eight and rejected four. On accepted frames, a 16 by 16 pixel test box near the matched points was mapped to the orthomosaic, then projected back using the same frame transform. The table reports the maximum distance of a returned corner to the nearest original corner in raw pixels.

| Sample index | Inliers | Median reprojection error (px) | Return error (px) |
|---|---:|---:|---:|
| 99 | 31 | 0.939 | 0.243 |
| 199 | 39 | 1.186 | 0.083 |
| 299 | 239 | 1.185 | 0.216 |
| 399 | 14 | 0.769 | 0.355 |
| 499 | 16 | 0.457 | 0.073 |
| 599 | 14 | 1.206 | 0.776 |
| 699 | 16 | 0.752 | 0.510 |
| 999 | 132 | 1.163 | 0.067 |

Indices 0, 799, 899 and 1099 lacked enough reciprocal SIFT matches and exhausted the available fallbacks. Leave these unmapped. Inspect overlap and independently identifiable landmarks before accepting a location. A reversible transformation can still map to the wrong panel. Multi-frame selection, absolute alignment and full-flight coverage remain unverified.

### Batch and Make Data regression

Added test_nested_local_and_shared_geojson to tests/test_heliorise.py and sorted imports. A common parent contains a local pair and two adjacent blocks in separate subdirectories sharing a master. The master also includes a third feature outside both blocks. Both discovery paths resolved all three pairs. The filter retained the expected feature ID on each block. Make Data received the original GeoJSON and wrote one label per block. Batch used an empty detector to isolate missing-defect import and reported one final issue per site. The existing archive test checks persisted results and exported rows. Detector quality and boundary-straddling labels need separate evaluation.

Nine focused tests passed on Windows CPU with 107 warnings. Ruff sorted imports and cleared its three findings. The earlier full-suite and GitHub results cover the application code before this supplemental test. The Windows Rasterio diagnostic remains open.

### Training, masks and the web app

The GPU fresh preset uses AdamW, 150 epochs, patience 30, initial learning rate 0.002 and five warmup epochs. Fine-tuning uses 25 epochs, patience 8, rate 0.0005 and 1.5 warmup epochs. Both have resume disabled. Retained these distinct defaults pending controlled GPU comparisons on held-out sites. Compare live metrics to worker records through pause and resume. Verify high zoom and rapid review site changes manually.

The web app connects VLM review and AI Advisor to backend instructions. Measure provider latency, usage and answer quality on a fixed task set before changing prompts. The exterior-background test checks implementation agreement only. Measure per-mask precision, recall and intersection over union against independently annotated pixels, including the optional mask. No field accuracy percentage is available.
