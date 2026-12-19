# Remaining implementation gaps — v2.1.10.68

## Closed or extended in this release

- Source parent-defect identity is retained across Make Dataset tile fragments.
- Inference consolidates compatible adjacent tile detections into one logical result for String Hot, String Short Circuit, Tracker Malfunction and Table Disorientation.
- Consolidated detections retain fragment count and contributing tile IDs in result/export metadata.
- PNG format, `.67` balanced holdout and grayscale mirror workflow remain unchanged.

## Remaining acceptance / limitations

1. The cross-tile stitcher uses geometry, orientation, class and gap thresholds. Validate and tune those thresholds against labelled production sites and actual string/table layouts to avoid joining neighbouring but separate defects.
2. Standard YOLO-OBB does not learn cross-image parent identity from the current label format; parent identity is preserved in the manifest and applied in post-inference reconstruction.
3. Validate inference output on the user's RTX 4090 and representative orthomosaics, including multiple close strings/tables and tile seams.
4. Full test suite, Windows/CUDA lifecycle, production dataset accuracy and external MCP host acceptance remain separate gates.
5. The four independent workstreams (MCP Co-Pilot, AI-controlled training, API modularization, independent worker architecture) remain separate and are not marked complete by this dataset/inference increment.
