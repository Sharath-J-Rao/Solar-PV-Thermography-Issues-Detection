# v2.1.10.0 — raw-image-primary Option 2 inference

## Option 2 processing and source priority

- Option 2 now always performs both inference passes: overlapping-window orthomosaic inference and full-frame raw-image inference. Raw images are no longer processed only when orthomosaic inference returns zero detections. A runtime orthomosaic inference/read failure is recorded, but does not stop the raw-image primary pass; registration is still attempted when raster georeferencing is valid.
- Registered raw-image polygons are the authoritative detections in the Option 2 primary map. Raw polygons are projected into orthomosaic pixel coordinates only after feature registration passes geometric quality checks.
- Cross-frame raw detections are deduplicated in map space. Orthomosaic detections are then compared with registered raw detections of the same class. Matching orthomosaic detections are suppressed; non-matching orthomosaic detections are retained as `orthomosaic_gap_fill`.
- Unregistered detections and detections whose mapped polygons have less than 60% of their projected area inside the orthomosaic remain in original image-pixel coordinates. They are not assigned map coordinates or included in GeoJSON.
- Successfully mapped raw detections appear once, in the primary map layer. This avoids an editable source-image preview copy diverging from the map vector that is ultimately exported. Original anomalous raw frames continue to be copied unchanged to the existing anomaly-image output folder.

## Optional position and calibration-related inputs

The new optional file/folder input is intended for exported photo-position metadata from the software used to process the flight. Recognised forms are:

- **DJI Terra:** POS CSV/TXT tables with image filename and latitude/longitude or projected X/Y coordinates; angle fields are retained as metadata but are not used to compute camera rays.
- **PIX4D:** `calibrated_external_camera_parameters` text exports with per-image X/Y/Z positions. Omega/Phi/Kappa columns are not silently reinterpreted as yaw/pitch/roll.
- **OpenDroneMap:** `geo.txt` with an EPSG or PROJ CRS declaration on the first line and per-image position records.
- **Agisoft Metashape:** XML camera reference positions where image labels and coordinate values are present, using an embedded CRS where available or the supplied CRS override.
- **XMP/EXIF:** GPS-position metadata stored in XMP sidecars or readable image EXIF.

For projected X/Y coordinates without a CRS declaration, the optional CRS override should be set to the CRS used by the export. If omitted, the orthomosaic CRS is used as the candidate-position CRS; this affects only the search window, not the final feature-matched transformation.

## Registration and no-calibration fallback

1. The app matches each detected raw frame against a position-guided local orthomosaic window when a usable camera position is available.
2. If there is no usable position, or local matching fails, the app matches against a bounded orthomosaic overview (maximum 4096 pixels on the longest dimension), estimates a coarse candidate location, and refines the match in a higher-resolution crop.
3. Feature matching uses SIFT descriptors, reciprocal Lowe-ratio filtering and RANSAC homography estimation. The current acceptance gate requires at least 14 inliers, at least 40% inlier ratio, median reprojection error no more than 2.8 preview pixels, at least 1.2% raw-frame feature hull coverage, and minimum 12% feature spread in each image axis.
4. A failed registration is a safe failure: raw detections remain in the original image coordinate system. The orthomosaic pass remains available as a separate gap-fill source because the system cannot reliably identify map-space duplicates against unregistered images.

This is **feature-verified image registration**, not full photogrammetric camera projection. A complete camera-ray solution would require compatible internal camera calibration, camera pose/orientation conventions, and surface elevation data; those are not currently used to calculate the map transform. Position exports only narrow the search region. The final image-to-orthomosaic homography must pass the feature checks.

## Output provenance

- The primary map GeoJSON includes `detection_source` (`raw_image` or `orthomosaic_gap_fill`) and `source_image` properties.
- Review CSV/JSON includes the same source fields, and the review table labels image-primary versus orthomosaic gap-fill detections. Raw-only detections remain image-pixel records; they are never silently converted into geographic coordinates.
- The API reports raw-image count, registered image count, unmapped raw detection count, orthomosaic gap-fill count and suppressed orthomosaic duplicate count.

## Scope carried forward

This increment changes Option 2 inference only. It does not implement the separately discussed training controls (selectable YOLO26 N/S/M/L/X variants, full optimizer selector, selectable validation split strategy) or the Negative Samples region-crop editor; those remain unchanged from the v2.1.9.9 base package.

## Verification boundary

- Python source compilation and embedded browser JavaScript syntax validation were performed for this increment.
- Existing test files were not modified and the automated test suite was not run.
- No Windows GUI session, H30T/FLIR sample-flight registration, representative DJI Terra/Pix4D/Metashape export integration, GPU inference session, or site-level positional-accuracy benchmark was performed in this environment. Registration must be checked against known control features and a representative flight before relying on its map positions for deliverables.
