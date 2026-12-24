# HelioRise 2.9.67.88 cp0054 field fix 1

## Why a promising training screen can give poor detections

The supplied YOLO26m-OBB file has finite parameters and the expected 41-class order. Its final six-epoch consolidation stage recorded 65.09% precision, 45.56% recall, 46.76% mAP50 and 28.92% mAP50–95. These are stage validation metrics. An individual class, an earlier stage or a selected-class average can look much better. Validation excludes predictions for classes marked unknown for that folder. The Metrics screen now reports that exclusion count for new runs. Do not mark absent classes as known negatives unless the site was checked for them.

This checkpoint has no embedded list of trained classes. With a standalone copy, automatic filtering cannot reliably identify which outputs had supervision. Validation instance counts are no longer treated as a training allowlist. A raw output also used to pass through the filter if technology mapping renamed it to a trained class. Filtering now happens before remapping. The existing cp0054 head selection correctly uses one-to-many with NMS for this file. Leave SOLARPV_FORCE_NMS_FREE unset.

## Local diagnostic

M25 and M26 contain 58 supplied issue polygons. Across 150 tiles the CPU adapter ran with 1024 px RGB tiles, 20% overlap, 0.45 NMS IoU and no extra contrast, raw fallback or technology remapping. Predictions were collected at 0.04, merged, then thresholded. Only raw hotspot and diode failure outputs were scored against the two labeled categories. A match requires the same class and polygon IoU of at least 0.50 against a reference oriented rectangle, once per issue, highest confidence first.

| Minimum confidence | TP | Unmatched predictions | Missed labels | Precision | Recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.25 | 36 | 161 | 22 | 18.3% | 62.1% |
| 0.55 | 35 | 95 | 23 | 26.9% | 60.3% |
| 0.75 | 33 | 57 | 25 | 36.7% | 56.9% |
| 0.90 | 24 | 21 | 34 | 53.3% | 41.4% |

At 0.25, 10 of 161 hotspot predictions matched 26 labels. Diode failure had 26 matches from 36 predictions against 32 labels. Review the hotspot misses, box sizes, annotation conventions and apparent false positives before using them as negatives. Label completeness and independence from training are unknown. These are diagnostic comparisons, not a certified test result. Confidence does not equal accuracy.

## Results with the new class selector

At 0.25 confidence applied directly in the adapter, restricting raw outputs to Hotspot and Diode Failure before merging yielded 41 correct matches, 200 unmatched predictions and 17 missed issues across M25 and M26. Precision was 17.0% and recall was 70.7%. This is a separate run from the threshold sweep above. Restricting classes prevents unrelated outputs from suppressing real issues but cannot fix poor classification.

| Class | Predictions | Labels | TP | Precision | Recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hotspot | 203 | 26 | 13 | 6.4% | 50.0% |
| Diode failure | 38 | 32 | 28 | 73.7% | 87.5% |

Forcing the alternate one-to-one head on the original low-threshold run and scoring at 0.25 matched just 7 of 58 issues, versus 36 of 58 with the validated head. Fine-tuning now preserves the validated head by default. Batch reuse checks the model digest, input file size and modification time, request settings, comparison settings, taxonomy and head override in addition to the existing issue comparison. Disable reuse if changing implicit defaults or external sidecar metadata.

## Recommended run

1. Keep the old weights. Extract the ZIP in a new folder. Start the normal launcher. In Detect choose the original PT, correct module technology, matching tile size and preprocessing. Under Model outputs select only classes intentionally being evaluated. For this two-class check use Hotspot and Diode Failure. The selector applies before technology mapping, so leave it empty for a complete inspection. Disable reuse of completed sites when comparing runs.
2. In Batch Detect use a fully annotated reference site. Read the new same-class precision, recall and F1 beside each site. Counts use eligible issue polygons before feedback, excluding layout classes. Review matches still use the more permissive coverage rules for editing. Unlabeled issues can depress measured precision. Avoid feeding any evaluation-site review data back into training.
3. Inspect representative training tiles and labels at full scale. Verify alignment, colors and class IDs. Correct missing positives and add confirmed hard negatives from training sites. Keep all crops and grayscale versions of one flight together. Use separate sites for training, validation and final testing.
4. In Train choose Recovery, select the supplied base PT and a separate validation folder. This uses one joint stage, 1024 px, batch 8, AdamW at 0.0003, AMP, no mosaic, validation every epoch and 1.75 hours of trainer time on CUDA. The time setting can change the number of epochs. Setup, recovery after a crash and final evaluation can extend wall time. Reduce batch to 4 on memory pressure. The preset resets optional replay, added grayscale copies and sequential training. Use the same preparation for detection.
5. If the checkpoint still underperforms, compare Fresh baseline on identical splits. It uses YOLO26s-OBB, a pretrained backbone when available, AdamW at 0.0005 and a separate 105-minute budget. Keep the better model based on full-site results. Choose confidence on validation, freeze it, then run the untouched test site once. Report per-class support and misses. Aim for at least 90% precision and 90% recall together. Object detection has no natural count of true-negative background boxes for ordinary accuracy.

This package contains source and tests only. No customer imagery, weights, GPU training or 90% guarantee is included. The original release notes and historical test reports describe the upstream build. The field-fix changes are documented here.

## Additional audit findings

Parallel dataset creation previously opened raster readers on worker threads and closed them from the parent. This reproduced a missing GDAL environment error on Windows. Readers now close on the opening thread in dataset generation and inference. The raster cache budget is converted from MiB to bytes.

The current exporter includes both the job and the issue scope in feedback IDs. Rejection and bulk cleanup previously looked only for older IDs. They now recognize both formats. Existing reviews have not been modified. Audit old positive feedback against rejected issues before reusing it.

The test suite checks current contracts for SQLite job state, class-facet counts, the shared training runner, patch-aligned VLM crops, optional RAM loading and the 24-tile default. The strict homography rejection test explicitly enables strict mode. A synthetic split fixture now contains different image tiles so it can exercise remapping without tripping the duplicate-image guard. No training images or evaluated labels were changed. Runtime checks include 2,000 reference boxes with 6,000 overlapping predictions, both model prediction heads, ONNX export, and real raster tiling. The local model checks used CPU PyTorch 2.9.1 with Ultralytics 8.4.231. GPU performance and accuracy on an unseen site remain unverified.
