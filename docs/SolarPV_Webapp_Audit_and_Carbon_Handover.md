# SolarPV v2.9.63 webapp audit, change log and Gemini Carbon handover

**Release decision — hold production training and unattended deployment.** The fixes below are on the GitHub test branch. The remaining UI checks, Windows acceptance, CUDA execution and full production data validation are open. This is a source review, synthetic stress test and regression audit. It does not certify every line or every end-to-end workflow.

## Source and scope

- Source archive was SolarPV_v2_9_63.zip. The original GitHub main branch declared 2.9.5. Work stayed on [release/v2.9.63-webapp-audit](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/tree/release/v2.9.63-webapp-audit) to avoid overwriting main. The branch overlays the supplied source on the older repository, so check for stale files before merging.
- Kept the original version number for this audit candidate. No production training, alteration of your own datasets, real email delivery or deployment occurred. All examples used temporary data.
- Reviewed code in the paths below and ran repository-wide syntax, static and regression checks. Manual inspection was targeted. Neither the stress loads nor the test suite prove absence of defects.
- Carbon's prior verification note conflicts with this specific ZIP. The archive read metadata before assignment at training.py line 2062. Direct calls failed in both summary modes. The subsequent fixes were verified separately. Earlier handover entries remain historical.

## Commit history and reasons

All links below point to the same repository. The exact file lists and diffs are available with each commit.

1. [e312e36 — stage v2.9.63](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/e312e36d84e935eb76ed0e85c7ecb4ab1229daf4). Imported the supplied application, tests, configuration, documents and bundled SDK assets onto a release branch. Kept the repository workflow definitions initially. The older main source was unsuitable for verifying this build.
2. [2056dea — regression cases](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/2056dea62dccbfa7e2bae0370eea271d03f63bfc). Added isolated OpenAPI, VLM response and two technology-specific run-history tests. Initial VLM fixture also needed correction to accept the positional message argument. The independent provider probe reproduced the parsing defect before the fix.
3. [9a9c82e — runtime and UI corrections](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/9a9c82e0e4725ba82047f56cb9f04f4d68217ebc). Fixed metrics, schema generation, Label Inspector, state encoding, replay controls and typing issues. Updated test fixtures. See component detail below.
4. [3c9fec1 — supervision, inference and worker changes](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/3c9fec1e50544fa171a007e156d7088da7e3e5bb). Separated incompatible supervision groups, preserved replay metadata, added label checks, corrected valid raster handling, isolated failed comparisons, changed incomplete-job delivery and strengthened worker health checks. Updated test coverage and restored the original uniform RGB test fixture.
5. [1ed431d — Actions configuration](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/1ed431d68ce821ec551409a5f16cc9ec873a2bc5). Set up Node 22 explicitly for JS parsing. Excluded build/dist directories and existing BUILD_INFO files from release packing so one generated manifest is written. Kept release gating intact. The connector returned no runs for queried commits. These edits do not establish a successful Actions execution.
6. [a20b956 — warmup restoration](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/a20b956afa872221458ed425ce0480a8feb31c8b). Reuse the saved explicit warmup if omitted during resume. Preserve explicit zero and auto mode. Reject invalid saved values. Added real BCE gradient checks around the warmup boundary.

## Training supervision and remapping

Three automatic safeguards and one optional mask describe this implementation. They operate at different stages. There are two class masks in the batch. The third automatic safeguard is computed at optimizer-step time. Negative BCE weighting is a separate scalar.

| Mechanism | Behavior and verification |
|---|---|
| Known classes | The source folder's active union determines which labels receive classification loss. Unknown logits receive zero direct classification gradient. Verified both one-to-many and one-to-one with a mixed two-image synthetic batch. |
| Confirmed absent | Strict negatives stay supervised even when the optional ignore rule is enabled. Validation now rejects duplicate absent indices and absence outside the known mask. |
| Inactive classifier rows | The trainer accumulates known classes across the optimizer step, takes the complement and protects inactive classification projection rows, optimizer state and EMA. Inspected snapshot and restore code. Full numerical AdamW, SGD, accumulation, multi-rank and long-term forgetting acceptance remains pending. |
| Incomplete-label ignore | Optional, off by default on a fresh run. After warmup, with a positive target elsewhere in the sample, high-confidence predictions at unassigned anchors can be ignored for eligible classes at probability ≥ 0.65. It cannot erase explicit strict negatives. Tested off, before warmup and at warmup. Existing resume logic can inherit an enabled flag from metadata. |

**Group collision.** In thermoai/training.py, the old group ID included technology and active classes only. Two folders could share active classes but differ on strict absence. The later folder could overwrite the first folder's absence record. The ID now includes sorted absent indices. Regenerate prepared manifests from trusted source metadata before relying on them. This cannot recover information lost in historical caches.

**Replay.** The replay bank now writes and restores known-absent classes separately, groups by both masks and technology, and rejects invalid or conflicting metadata. Loading a corrupt existing supervision manifest no longer silently empties it. Existing replay records lacking absence metadata cannot reconstruct missing declarations. Verify or rebuild affected replay banks from the originals. The random sampling cap can omit a technology on small samples. A test now checks the cap and complete grouping separately. No new distribution guarantee was added.

**Last check before augmentation.** FolderMaskYOLODataset rejects invalid, out-of-range, nonintegral, unknown or strictly absent positive target indices. This reduces the risk that stale labels silently train under the wrong mask. Confirm a complete fresh dataset scan on the workstation.

**Remapping.** Checked 41 indices × 4 technology modes × 2 consolidation settings. Verified inference versus scalar mapping after exclusions, focus deduplication, idempotence and original index preservation. This is an internal consistency check. A separate 100-site raster test mapped dirt to hotspot index 1 on 50 crystalline sources and cell_failure index 21 on 50 thin-film sources in both original and grayscale datasets. The 41-class mapping itself was preserved. Review the unresolved policy difference where the resolver treats other as poly while the scalar/inference helper leaves other unchanged. Do not silently assign a physical technology to an unknown site.

## Detailed component log

| Area and files | Failure or risk | Change and verification |
|---|---|---|
| Training history — training.py | Summary and full reads raised UnboundLocalError, breaking history and metrics. Sequential stage rows bypassed the technology rollup. | Load run metadata first. Reuse one classwise reader for aggregate and stages. Refresh selected, active and all summaries. Tested both technologies, live CSV and history. Consolidated weighted metrics should still be compared to ground-truth recomputation. |
| Training panel — web/index.html | 0% focus replay became 15%. UI offered 80% while API caps were 50% focus and 30% replay. | Preserve explicit zero, validate both limits before scan/start, match field limits to API. Test actual network payloads under all presets before production. |
| State persistence — web/index.html | PUT ui-state returned 422 for openTabs because the backend accepts strings. | Add tagged encoding for structured values on periodic and pagehide saves, decode on restore, exclude hosted token, preserve legacy plain text. Chromium navigation no longer returned 422. Full cross-session tab restoration remains to test. |
| OpenAPI — labelinspector.py | Unresolved locally imported Response annotation blocked schema creation. | Explicit response class and no inferred response model on the binary endpoint. OpenAPI generated 213 desktop paths and 209 hosted paths in tested profiles. |
| Label audit — labelinspector.py | Missing re/json imports caused VLM verdicts to disappear inside a broad exception. Attempts were reported as use. | Parse boolean replies, report successes and failed attempts separately. A local positive response now surfaces ground_overlap. No live Ollama result claimed. |
| Label edits — labelinspector.py | Same-process concurrent edits shared a PID temporary filename and could lose the file before replace. | UUID temporary names isolate writes. Concurrent backup test passed. Conflict resolution for simultaneous human edits remains a separate concern. |
| Raster inference — inference.py | Valid uniform tiles were classified as NoData based only on intensity range ≤2, triggering a false no-coverage error. | Keep coverage-based masking. Removed intensity-only skipping. Restored unmodified uniform test data. Inference and multiband tests passed. Valid flat tiles now cost inference time. |
| Batch comparison — batch_detect_compare.py | An intentionally failing detector produced a completed job and could create false missed-issue feedback. | Bind the correct prediction callable per site, retain failure details, skip comparison for failed coverage, report failed or partial_error, continue with remaining sites. Fault injection now gives a failed job and zero missed additions. Browser orchestration also requires separate verification. |
| Job delivery — inference_job_runner.py | Auto-delivery could proceed despite failed assets. | Persist failed-asset counts. Fail complete coverage loss with no detections. Preserve partial detections for review with a warning and suppress automatic email for affected results. Full delivery integration and partial-job UI still require validation. |
| Polling worker — inference_worker.py | An idle database could pass service checks without a live heartbeat. Long tasks could exceed heartbeat freshness. | CLI requires a polling heartbeat. Refresh every 30 seconds during a claimed job and stop the thread on exit. Retain direct database diagnostic behavior. Missing and fresh CLI cases passed. A fresh heartbeat establishes process liveness only. |
| Static correctness — radiometry.py and inference.py | Any and Sequence were missing from type imports. | Added imports. Ruff undefined-name and unbound-local checks passed. |
| Tests and packaging | 24 assertions pinned v2.9.59, old PNG/TIFF fixtures supplied incompatible Pillow modes, marker test expected literal backslash-n, route test assumed eager routers and a handwritten JS parser rejected bundled React. | Aligned version checks to 2.9.63, infer image mode from dtype, verify actual newline, use OpenAPI paths, parse all scripts with Node. Isolate mock runtime resolution and cached module imports. Move BatchNorm test into the training profile. Retain outstanding UI assertions for independent reconciliation. |

## Verification and limits

- Baseline after installing basic dependencies, Linux Python 3.12.16, 651 passed, 95 failed, 9 skipped. Initial incomplete dependency run had 118 failures. These are test counts, not unique bugs.
- Latest full suite before the final warmup patch, 710 passed, 54 failed, 6 Windows-specific skips and 330 warnings. Zero additional failing test IDs relative to the 95-failure baseline. Dependencies and fixtures evolved. This cannot prove zero regressions.
- After the warmup patch, 74 focused cases passed, including YOLO, ONNX export and decode, supervision, worker runtime, queue, batch dataset creation and newly added regression cases. No entire-suite rerun after that last patch.
- Generated validation and serialization schemas for 59 Pydantic models. 4,875 single-field probes yielded 436 accepted and 4,439 validation rejections. No unexpected exception. Missing required fields can account for rejections. This is not full business-rule verification.
- Linux CPU computation using torch 2.14.1+cu130, torchvision 0.29.1+cu130 and Ultralytics 8.4.231. Ten synthetic 128×128 forward/backward cases across N/S/M/L/X, NWD weight 0 and 0.25. Both score tensors had finite gradients, zero direct unknown gradients and nonzero known gradient sum. No production parameters or dataset were used. Do not extrapolate to 1024 CUDA, AMP or model accuracy.
- 24 concurrent in-process clients per profile. Desktop, hosted local and hosted external dispatch each served 600 GETs to projects, health and UI state with 600 HTTP 200s. Approximate p95 was 74, 97 and 79 ms, respectively. These figures exclude network/TLS, load balancers, GPU compute and large uploads.
- SQLite queue with 1,024 submissions, 64 distinct jobs, 960 reused requests, 128 competing claims and one winner. No lost or duplicate jobs observed in the probe. This does not validate multiple physical hosts.
- Batch generation and grayscale mirroring completed for all 100 synthetic sites. No production orthomosaics or real model weights were available for quality scoring.
- Clean-extraction preflight at the intermediate snapshot passed with zero required failures. Rasterio 1.5.2 and ONNX Runtime GPU 1.32.0 imported. Listing CUDA/TensorRT providers does not prove GPU execution. Ruff critical checks and mypy on the three workflow targets passed. Chromium at 1366×768 visited Projects, Annotate, Label Inspector, Make Dataset, Train, Train VLM, Detect, Review and the AI/VLM control.
- External polling dispatch still exposes the training endpoint on the API. A headless queue worker and a restricted inference-only web deployment are different requirements. The provided Compose split shares one local SQLite volume. Treat dedicated inference-only hosting as unverified.
- Pending Windows Python 3.10, CUDA NMS, high-resolution GPU memory, production data, real Ollama qwen2.5vl:7b, external email, cloud storage, Docker, multi-host failover and complete manual line-by-line review. The GitHub connector returned empty workflow lists. No remote CI result has been inferred.

## Prompt for Gemini Carbon

Work on the latest audit branch and read the handover, implementation register and failure appendix below. Compare the actual source to the report before touching code. Preserve existing user-facing components, training options, saved settings, review data, raw versus orthomosaic workflows, native CRS per asset, canonical taxonomy, protected supervision and Windows Python 3.10 CUDA compatibility.

1. Print short, timestamped progress entries on screen as you work. Include component, operation, observed result, fix and retest. When a long command is running, report the last real result and current test stage. Keep the detailed log in the existing handover and register. Do not output private reasoning or large code dumps.
2. Check Actions on the exact branch SHA. Inspect jobs, annotations and failing steps. Repair workflow configuration, dependency resolution, platform-specific commands, build manifest uniqueness and artifact integrity. Keep real tests and required quality checks enabled. Verify branch triggers and runner availability before claiming a pass.
3. For every failed test in the appendix, reproduce the intended workflow in a browser or API. Identify stale markup checks versus missing features. Replace brittle assertions with equivalent behavioral checks only after proving the behavior. Restore missing controls and preserve every existing capability. Do not add inert HTML tokens or weaken tests to make CI green.
4. Review component by component, line by line. Build a file and route inventory and record reviewed ranges, callers, dependencies, tests and gaps. Include installers, launcher, API, UI, projects, settings, annotation, label cleanup, dataset indexing, Make Data, training, replay, validation, worker orchestration, batch and raw processing, review, GIS, exports, AI/VLM, email, retention, backup, telemetry, scheduling, hosting and CI. Fix confirmed defects and audit every connected component after each change.
5. Run all 41 remap cases against an independently approved class table through annotation, dataset, grayscale, training, masks, replay, sequential metrics, inference, review and exported GeoJSON/KML. Resolve unknown technology policy explicitly. Test PID and coldspot exemptions, rare classes, source masks with equal active sets and different confirmed absences, replay sidecars, hard-negative weighting, duplicate samples and train/validation leakage. Compare per-class metrics from original predictions against any consolidated summary.
6. Run isolated live trainer smoke tests on Windows with the intended 1024 M-OBB configuration. Verify batch construction, transforms, both gradients, true positive learning, missing labels, strict negatives, toggle and warmup, AMP, optimizer momentum, EMA and resume. Compare active and inactive rows numerically before and after accumulated steps. Validate checkpoint interruption, best model, ONNX export and real inference parity. Never launch full production training automatically.
7. Stress authorized isolated hosts with increasing concurrency and recorded resource ceilings. Include mixed good/bad batches, duplicate uploads and retries, partial rasters, very large imagery, rotated coordinates, 16-bit thermal data, worker restart, cancellation, delivery retries and crash recovery. Verify each input has a traceable outcome. Preserve good results and prevent incomplete coverage being reported or emailed as clean.
8. Test an explicit inference-only deployment with training and model-building operations unavailable through every entry point including automation. Verify role boundaries, queue fairness, worker liveness, ownership, recovery, authenticated downloads, export completeness and per-user isolation. Preserve normal desktop and full hosted profiles. Keep single-host and multi-host capabilities accurately labeled.
9. Measure CPU, RAM, VRAM, throughput, latency, file handles and disk growth. Fix duplicate scans, unbounded caches, unnecessary copying, stale subscriptions, repeated model loads, dead code and excessive abstraction where measurements justify it. Strengthen missing validation, error reporting, recovery and test coverage. Avoid broad rewrites and duplicated implementations.
10. Retest from a fresh extraction and compare failed IDs, skipped tests, warnings, outputs and performance to this baseline. Update the audit log with exact cause, before/after behavior, file and symbol, commit, evidence and remaining risk. Return the versioned ZIP, Markdown report and concise readiness decision. Mark unavailable verification explicitly. Leave production training on hold while critical checks remain open.

## Outstanding failures from the full suite

Each entry below is an observed failed check. Some tests combine multiple behaviors. The first failing assertion can hide later checks. The strings are diagnostic excerpts and may refer to obsolete UI identifiers.

1. `tests/test_api_workflows.py::test_ui_and_review_endpoint` — `assert 'Solar PV Thermography AI'`

2. `tests/test_audit_pdf_followup.py::test_ui_html_is_loaded_from_packaged_static_asset` — `assert 'Solar PV Thermography Detection App'`

3. `tests/test_detection_review_ui.py::test_detect_review_ui_uses_server_pages_and_streams_exports` — `assert 'fetchAllRunDetectionsForAsset'`

4. `tests/test_detection_review_ui.py::test_native_tile_viewer_includes_pan_zoom_and_editable_obb_overlay` — `assert 'id="nativeTileDialog"'`

5. `tests/test_detection_review_ui.py::test_selected_detection_displays_technology_specific_pdf_guidance` — `assert 'id="defectGuidance"'`

6. `tests/test_detection_review_ui.py::test_tile_profiles_start_with_saved_settings_default_before_api_load` — `assert '<select id="mdTileProfile"><option value="640x512">640'`

7. `tests/test_detection_review_ui.py::test_hosted_resumable_folder_upload_uses_bounded_chunk_streams` — `assert 'let session = null, firstStatus = null;'`

8. `tests/test_detection_review_ui.py::test_hosted_detection_queue_dashboard_shows_safe_live_status` — `assert 'id="gpuQueueSummary"'`

9. `tests/test_full_taxonomy_training.py::test_training_and_make_dataset_features_are_visible_in_ui` — `assert ('full configured qc taxonomy'`

10. `tests/test_hosted_mode.py::test_hosted_ai_copilot_is_disabled_by_default_without_affecting_training` — `assert 'data-tab="ai" title="AI Co-Pilot and MCP connector" hidden'`

11. `tests/test_installation_persistence_and_live_metrics.py::test_metrics_tab_has_an_independent_active_job_poll_fallback` — `assert 'async function pollActiveTrainingMetricsTab()'`

12. `tests/test_module_type_inference.py::test_ui_exposes_required_module_type_and_folder_dataset_mode` — `assert 'id="moduleType" required'`

13. `tests/test_module_type_inference.py::test_ui_uses_sse_progress_with_a_compatibility_polling_fallback` — `assert 'function waitForJobEvents(jobId, onUpdate)'`

14. `tests/test_roadmap_high_value_features.py::test_vlm_detection_ui_is_linked_to_selected_issue` — `assert 'vlmFocusedCrop'`

15. `tests/test_roadmap_high_value_features.py::test_vlm_connection_test_and_maintenance_cleanup_and_ui_wiring` — `assert 'testVLMConnection'`

16. `tests/test_roadmap_high_value_features.py::test_dedicated_vlm_config_and_sidebar_ui` — `assert 'toggleVLMSidebar'`

17. `tests/test_roadmap_high_value_features.py::test_endpoints_catalog_and_mcp_verify_and_auto_configure` — `assert 'setSidebarMode'`

18. `tests/test_roadmap_high_value_features.py::test_ui_setup_components_and_docker_host_endpoints` — `assert 'setupComponentsCard'`

19. `tests/test_sequential_class_finetuning.py::test_sequential_class_finetuning_request_and_ui_toggle` — `assert 'sequentialClassFinetuning'`

20. `tests/test_settings_persistence.py::test_settings_ui_contains_application_folder_control` — `assert 'Application data &amp; environment folder'`

21. `tests/test_settings_persistence.py::test_ui_store_uses_persistent_cache_before_localstorage` — `assert 'Object.prototype.hasOwnProperty.call(UI_STATE_CACHE, k)'`

22. `tests/test_v2_9_10_run_history_and_live_ui.py::test_ui_exposes_live_hero_12h_filter_and_clear_controls` — `AssertionError: Missing UI token: metricsLiveHero`

23. `tests/test_v2_9_22_exe_and_audit_fixes.py::test_pyinstaller_spec_and_email_ui_controls_valid` — `assert ('id="emAuto"'`

24. `tests/test_v2_9_26_training_and_metrics_fixes.py::test_ui_live_preparing_placeholder_and_replay_controls_present` — `assert '__live_preparing__'`

25. `tests/test_v2_9_27_inference_review_export_fixes.py::test_review_ui_submit_review_and_manual_export_dedup_guards_present` — `assert 'esc(savedStatus)'`

26. `tests/test_v2_9_28_vlm_labels_annotation_fixes.py::test_annotation_yaml_quotes_special_paths_and_copilot_ui_monitors_chained_jobs` — `assert "['start_training', 'train_from_make_data_job'].includes(action.tool)"`

27. `tests/test_v2_9_29_classwise_sync_and_mcp_fixes.py::test_final_eval_save_dir_priority_and_ui_auto_classwise_selection_present` — `assert 'classwiseUserCustomSelection'`

28. `tests/test_v2_9_30_separate_seq_metrics_and_pos_audit.py::test_ui_exposes_separate_standard_and_sequential_metrics_subtabs_and_stage_selector` — `assert 'id="metricsSubTab"'`

29. `tests/test_v2_9_31_default_nms_and_module_size_filter.py::test_default_class_agnostic_and_containment_nms_keeps_one_box_per_module` — `assert 'id="classAgnosticNms" checked'`

30. `tests/test_v2_9_32_save_all_and_missed_geojson.py::test_ui_exposes_save_all_and_missed_geojson_importer` — `assert 'id="btnSaveAllDetections"'`

31. `tests/test_v2_9_33_email_hosted_rbac_vlm_audit.py::test_full_asset_canvas_loads_all_imported_geojson_boxes_beyond_100_page_limit` — `assert 'pageSize: 2000'`

32. `tests/test_v2_9_37_hybrid_spanning_ui_vlm_rag_audit.py::test_multi_issue_umbrella_box_suppressed_and_local_vlm_and_studio_ui_parity` — `assert "ADDED_ISSUE_COLOR = '#ff2bf2'"`

33. `tests/test_v2_9_39_detect_zip_upload_support.py::test_detect_and_review_ui_exposes_zip_upload_controls` — `assert 'id="orthoUploadFile"'`

34. `tests/test_v2_9_41_reflectance_qgis_vectors_geojson_and_api.py::test_clear_all_reflectance_store_api_copilot_rbac_and_ui_controls` — `AssertionError: Missing UI token in v2.9.41: reflectanceMapPath`

35. `tests/test_v2_9_42_detection_review_and_client_isolation.py::test_ui_and_external_client_isolation_contracts` — `AssertionError: Missing v2.9.42 UI contract token: quickStatusAndAdvance('confirmed')`

36. `tests/test_v2_9_43_makedata_training_email_inspector_retention.py::test_label_inspector_bowtie_guard_and_retention_dedup_walker` — `assert 'self-intersecting polygon corners'`

37. `tests/test_v2_9_44_detect_review_workflow_closure.py::test_detect_review_vlm_refresh_hook_and_project_single_issue_reflectance_fallback` — `assert 'refreshDetectionPage(true)'`

38. `tests/test_v2_9_48_fast_startup_schemas_ci_affine_and_email.py::test_fast_startup_launcher_backend_frontend_and_retention_speed` — `assert 'const _bootLocalState = seedLocalUIStateSync();'`

39. `tests/test_v2_9_49_radiometry_adu_guard_and_detect_ui_layout.py::test_detect_review_ui_viewport_containment_hud_nowrap_and_option2_layer_debloat` — `assert 'main{min-height:0;min-width:0;overflow:hidden;display:flex;flex-direction:column}'`

40. `tests/test_v2_9_50_poly_thinfilm_consolidation_and_twomodule_split.py::test_default_on_poly_hotspot_and_thinfilm_cell_failure_remapping_and_detection_parity` — `assert '<input id="mdMapHotspot" type="checkbox" checked />'`

41. `tests/test_v2_9_51_poly_pan_raw_check_and_missed_diagnostics.py::test_p_draw_polygon_h_pan_shortcuts_and_missed_log_ui_wiring` — `assert 'id="btnDetPoly4Tool" onclick="setDetVectorTool(\'poly4\')"'`

42. `tests/test_v2_9_52_batch_detect_geojson_and_settings_folder_map.py::test_ui_exposes_batch_folder_detect_tab_and_extended_settings_folder_map` — `assert 'id="detLeftTabBatch"'`

43. `tests/test_v2_9_55_uploads_shortcuts_and_cycle12_audit.py::test_universal_image_uploads_and_ctrl_tab_shortcut_wiring` — `AssertionError: Missing upload input #annotToolbarUploadFile`

44. `tests/test_v2_9_55_uploads_shortcuts_and_cycle12_audit.py::test_export_geojson_route_preserves_missed_diagnosis_raw_check_and_mechanical_zero_state` — `assert 'missed_reason_code,missed_reason,raw_present_in_images'`

45. `tests/test_v2_9_56_kml_hosted_vlm_uploads_retention_and_rbac.py::test_kml_export_core_route_plugin_and_ui_wiring` — `assert 'onclick="exportKML()"'`

46. `tests/test_v2_9_56_kml_hosted_vlm_uploads_retention_and_rbac.py::test_hosted_copilot_disabled_ui_vlm_attachment_isolation_and_rbac` — `assert "let sidebarMode = 'vlm';"`

47. `tests/test_v2_9_57_1_hybrid_wiring_3panel_triage_and_harvest_ui.py::test_harvest_to_train_handoff_and_queue_open_on_canvas_ui_wiring` — `assert 'function sendHarvestedFeedbackToTrain()'`

48. `tests/test_v2_9_57_2_hardneg_png_geotiff_vlm_ollama_and_batch_hybrid.py::test_batch_detect_forwards_hybrid_params_and_single_site_geojson_import_ui_handoff` — `assert 'Hybrid Pass-2 + Thermal String-Hot &amp; Hotspot Recovery'`

49. `tests/test_v2_9_57_5_vlm_training_studio_ui_ollama_builder_and_qwen2vl_fix.py::test_vlm_training_ui_controls_rbac_and_task3_plan_present` — `AssertionError: Missing VLM Studio control #vlmTrainSubTab`

50. `tests/test_v2_9_57_autograde_hierarchy_multiview_and_vlm_strip.py::test_multiview_4plus_glare_suppression_hotspot_proposals_and_3panel_vlm_strip` — `assert 'id="fMinDeltaT"'`

51. `tests/test_v2_9_59_helium_ui_mandet_isolation_feedback_jail_and_retention.py::test_helium_ui_design_system_resizable_docks_settings_search_and_svg_integrity` — `assert '--bg:#0e131a;--panel:#141a23;--card:#1a222e'`

52. `tests/test_v2_9_8_fixes.py::test_ui_includes_focus_catalog_and_download_log_button` — `assert 'getFocusClassCatalog'`

53. `tests/test_vlm_auditor_and_model_upload.py::test_ui_includes_vlm_auditor_and_model_upload_controls` — `assert 'savedModelSelect'`

54. `tests/test_vlm_review_ui.py::test_vlm_review_is_a_separate_conversational_subtab_and_never_mutates_without_approval` — `assert 'sendVLMChat'`
