# SolarPV MCP Co-Pilot

The optional MCP Co-Pilot is a separate stdio process connected to an already running SolarPV API. It never creates or initializes the application.

## Install and start

Run `Install_MCP_Components.bat` from the release folder. The installer resolves the same validated permanent application folder as the main launcher, ensures the versioned app source is installed under `<application-folder>\\app\\<version>`, and installs the MCP extra into `<application-folder>\\venv`. It does not install the package in editable mode from the ZIP extraction directory.

The AI Co-Pilot workspace shows the client configuration. Use the absolute Python executable from the permanent venv and restart the external MCP host after saving the configuration.

## Read-only and approval-bound tools

Read-only capabilities include health/status, projects, datasets, jobs, detections and inference summaries. The Co-Pilot also supports VLM pattern analysis over bounded detections, project pattern listing, and staging a save-pattern proposal.

Mutating actions include batch reclassification, saving a visual pattern, job lifecycle changes, settings changes and training/detection starts. Each staged action requires a separate host-side approval. Approval tokens are short-lived, single-use and bound to the conversation that created the proposal. A declined, missing, stale or cross-conversation approval fails closed.

Batch reclassification proposals include expected source classes. Before execution, SolarPV rechecks the current detection record so a detection changed since review is not silently overwritten.

## VLM integration

The `analyze_detection_patterns` read tool inspects bounded thermal crops from the selected inference run. It can compare across source classes rather than assuming a particular defect class. A review accepts at most 100 detection IDs and sends image crops in batches of 16. The crop includes a 20% buffer on each side when source image geometry is available.

`list_visual_patterns` is scoped to the active SolarPV project. `save_visual_pattern` is a separate approval-bound action. Use a separate project for each site whose visual pattern memory must remain isolated.

## Training experiments

The AI training planner uses aggregate data summaries and records a source fingerprint and validation split. Planned experiments must be explicitly approved before each run starts. The comparison endpoint accepts only eligible completed runs from the same source fingerprint and project with validation evidence. MCP cannot deploy or promote model artifacts.

## Hosted and security boundaries

The MCP bridge inherits the API's authentication and storage boundaries. It does not add user identity, role-based access control or multi-tenant isolation. Use it only with a trusted local API or an appropriately secured hosted deployment. Do not place provider keys or bearer tokens in source control or this document.


### Make Data workflow tools (interim v2.1.10.73)
The MCP server now exposes:
- solarpv_start_make_data: queues a single GeoTIFF/issue GeoJSON into the existing dataset builder. Requires host-user approval.
- solarpv_start_batch_make_data: queues folder-based pairing and independent datasets. Each raster keeps its native CRS. Requires host-user approval.
- solarpv_get_job_status: polls the persisted Make Data job with its returned job_id (existing tool).
- solarpv_cancel_job: requests cooperative stop through the existing lifecycle endpoint (existing tool, approval required).
- solarpv_train_from_make_data_job: starts the existing training service from a **fully completed** Make Data job without disclosing a YAML/path to the MCP model. Requires approval.

The Co-Pilot allows the corresponding start_make_data, start_batch_make_data, train_from_make_data_job tools, each staged for explicit approval. The browser uses asynchronous Make Data POST /api/v1/dataset/make-job or /api/v1/dataset/make-folder-job; job status at GET /api/v1/jobs/{job_id}/status; job result at GET /api/v1/jobs/{job_id}; cancellation at POST /api/v1/jobs/{job_id}/cancel; and approved training handoff at POST /api/v1/dataset/jobs/{job_id}/train.

The full autonomous training -> inference -> review workflow is **not yet implemented**. Dataset job workers are currently in-process and not resumable after API process loss. Treat this as an interim source implementation pending real-data and runtime acceptance.
