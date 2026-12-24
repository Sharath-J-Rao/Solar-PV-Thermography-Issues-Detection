# Full project maintenance (CP0128)

This release uses the existing locally locked Full MCP approval policy for both the web interface and the MCP server. It does not enable that policy automatically or change the project's existing access credentials.

## One-time setup on the workstation

1. Install this archive in the existing HelioRise workspace and launch it normally. Preserve the `Files` data folder and all model/checkpoint folders.
2. In Global Settings → Folder Paths set DataParentFolder to the project parent, for example `D:\Sharath(DONT DELETE)\Solar PV Thermography Detection`.
3. From the workstation-local HelioRise UI, go to AI Co-Pilot / MCP policy, select **Auto-approve all tools (full)**, check **Allow remote systems (LAN / Tunnel / ChatGPT)**, then **Save & Lock Policy**. This is a one-time explicit authorization; the remote clients cannot change their own permission level.
4. Reconnect MCP clients to the existing authenticated `/mcp` endpoint. In the browser, open **Project maintenance** from the MCP settings or navigate to `/project-maintenance` on the same authenticated HelioRise origin.

## Operations

`solarpv_project_maintenance` and `POST /api/v1/system/mcp-source/project-files` share the same implementation. Use `root_kind=project` for the configured parent folder or `root_kind=source` for the installed source tree.

- `list` with `relative_path`, optional `offset` and `limit`; `stat` returns current size and SHA-256.
- `read` returns a bounded portion of any permitted file, with `format=text` or base64 by default. Use `offset` and `length` for binary data or large files.
- `write` accepts UTF-8 `text` or base64 content (up to 8 MiB); `patch` performs a unique text substitution and validates Python syntax.
- `copy` copies an existing file to another project-relative path without loading it all into RAM. For big model files, use this operation or the app's existing upload path.
- `mkdir` creates a directory. Writes and copies require the target's current `expected_sha256`, or `missing` for a new file. Existing targets are backed up under `.project_maintenance_backups` before replacement.
- `select_checkpoint` accepts an existing nonempty project `.pt` and `purpose=training`, `inference` or `both`. It changes the selected model, not its weights. Fine-tuning uses the selected checkpoint with ResumeFromLast disabled; scheduled runs keep their saved explicit overrides.

Registered weight files cannot be overwritten, because that would invalidate model lineage. Copy to a new filename, register and select the new checkpoint. Do not promote a candidate without comparing the separate validation set. No files are deleted. Credential files, runtime databases, permissions, virtual environments, symbolic links, and paths outside the selected root are not exposed. Maintenance mutations are refused while active jobs or the sequential scheduler are running. Edits to already-loaded source require a normal application restart; no remote shell or automatic process execution is provided.

The existing model selection, project settings, source search and source edit tools remain available. File maintenance through the browser uses the same bearer credential and policy checks as the MCP endpoint. Revoke the full policy or rotate the existing tunnel token if it is no longer needed.
