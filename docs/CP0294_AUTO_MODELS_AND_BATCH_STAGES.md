# CP0294 — model selection, bounded VLM training and stage-by-stage batch evidence
- Auto mode ranks completed registered YOLO-OBB checkpoints by class coverage, validation mAP50, recall and precision, checks compatible technology and taxonomy, and verifies the chosen artifact checksum. Explicit manual paths remain supported. Without eligible measured models, existing configured fallback remains.
- VLM promotion without explicit workspace recommends the highest gate-passing candidate and refuses a known accuracy downgrade. Existing artifact, held-out and smoke-test promotion gates remain. This does not automatically activate a new runtime.
- Quick Train extracts at most 400 class/site-balanced training crops and 100 independent held-out crops, then caps optimizer steps at 50. Preparation, downloads and evaluation duration are not guaranteed.
- Batch reports equivalent one-to-one ground-truth scoring before YOLOE, after YOLOE and following VLM review; distinct newly recovered/lost reference matches and execution/skip reasons. Macro proposals are not counted as accepted predictions.
- Original annotations and consolidated YOLO feedback remain unchanged; no QGIS edits.
- Tests: 18 passed; one unrelated XML metadata test blocked by missing defusedxml in local environment. JavaScript syntax passed. Real WS14 YOLOE execution, model selection, and VLM quick-training performance need live acceptance.
- Pending: automatic training of both models, visual-only evidence policy, dedicated learning chat, and safe backend restart control.
