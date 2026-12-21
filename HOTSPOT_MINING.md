# Hotspot precision and automatic hard-negative mining

Keep the existing checkpoint as a baseline. Starting over on the same inputs can reproduce the same problem. Start with a short fine-tune using corrected labels, representative clean PV modules, and the original image scale. Compare with a fresh initialization only on the same split and settings.

## Evidence from the supplied checkpoint

In the two-class M25/M26 diagnostic described in FIELD_AUDIT.md, hotspot precision was 13/203 (6.4%) and recall was 13/26 (50%). At least 186 of 190 unmatched hotspot boxes were more than 20 pixels from every supplied issue polygon. Even at confidence 0.90, only 4 of 17 predictions matched. The checkpoint responds to normal-looking module patterns or real anomalies absent from the reference file. Check the references before deciding which is which. The original training registry and completeness of these annotations are unknown.

The dataset builder omits automatic background tiles, and the positive dataset scanner excludes empty labels. This protects partially annotated sites but can leave too little clean background in training and validation. Earlier class-only exports also went to sources.json while training read negative_samples.json. Individual rejected crops were previously registered as negative for every class. These pathways can explain a gap between aggregate validation metrics and field performance. The original run's exact mix cannot be reconstructed from its weights.

## Recommended first run

1. Reserve a separate fully annotated site with representative healthy modules. Use Testing dataset or Source-folder holdout. Keep the two diagnostic sites out of training if reusing these scores. Review both missing hotspots and false alarms on training sites.
2. In Detect & Review reject individual false hotspots. Use the entire-class feedback action only when the selected classes are absent throughout the image. Register genuinely clean background under Train → Negative Samples. Include glare, seams, warm but healthy panels and other common lookalikes. Review and add genuine missed hotspots as positives. Avoid treating all unmatched detections as errors.
3. Re-submit older class-only exports after review. Legacy reviewer crops with no class scope are skipped. The old files remain unchanged. Scan again and check the eligible training image count. Zero indicates there is nothing to mine. A hard-negative count alone does not establish hotspot eligibility.
4. Leave Automatic hotspot hard-negative mining on. Fine-tune from the saved checkpoint with the IR recovery settings, native 1024 px tiles and consistent contrast. Compare against a run with mining off using identical sites and seed. Check class-specific precision and recall at fixed confidence and IoU on the full held-out orthomosaic. A 90% target needs new evidence. No training duration or precision is guaranteed.

## What the switch does

For each training image and each YOLO head, rank unassigned hotspot anchors with scores of at least 0.25 on known, confirmed-absent hotspot examples. Up to 16 receive twice their normal negative BCE weight, capped at 4× overall. Other classes and positive targets keep their existing loss. This online selection refreshes every step. It never creates labels from inference predictions. The epoch log counts boosted anchors across both heads, including repeated views of the same image.

Reviewer feedback now trains only the rejected class. Hard and class-scoped negatives stay in training. Explicit site holdouts exclude registered negatives when source asset paths match the export manifest. Renamed assets, missing provenance, older external datasets and image-level splits cannot establish site independence. Ensure sources are disjoint. Generic unscoped hard penalties keep their previous loss without an online boost. The switch controls the additional weighting only.

The package contains application code and tests. No checkpoint, training images, site references or private review files are bundled.
