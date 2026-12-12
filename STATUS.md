## Current release — v2.1.10.31

The `.31` source adds no-data orthomosaic tile skipping with separate counts, strengthens ONNX input/max_det contract checks, and updates the four regression test references plus a three-overlap regression case. Test modules were edited, but no tests were executed. Testing Data remains untouched.

The first production audit is source-remediated except for the larger headless inference-runtime extraction and future multi-modal input support. The regression report's source fixes are included from `.30`; the previously identified test references are now corrected in `.31`. Windows/OneDrive runtime acceptance and real GPU/provider parity remain unverified. Photogrammetry (#15) is deferred. Items #10, #13, #16, #19 and #21 remain excluded; AI/MCP remains later.
