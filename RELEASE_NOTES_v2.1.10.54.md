# SolarPV v2.1.10.54 — AI Co-Pilot access and provider pacing

## Included
- Provider adapter for configured OpenAI-compatible (including Gemini-compatible endpoint) and Anthropic providers, with optional ordered fallback providers.
- App-side per-provider request pacing defaults to 3 requests per minute (`SOLARPV_AI_MAX_RPM`), with a bounded configuration range. Provider `Retry-After` cooldowns are honored and a 429 can move to another configured provider.
- AI Co-Pilot UI supports image/file selection, directory selection where supported by the browser, drag-and-drop, upload previews, and attachment-aware chat.
- Allowlisted actions can propose settings changes, start training/detection, cancel jobs, and add/reclassify/exclude detections. Mutating actions require explicit approval in the UI.
- Read tools expose job status/errors, settings, and detections. MCP connection status UI from v2.1.10.53 is retained.

## Validation
Python source syntax was compiled and the packaged archive was checked for ZIP corruption. No automated tests, browser tests, or actual provider calls were run.

## Important limits
The application-side pacing reduces request bursts; it cannot guarantee that an external provider account will never hit its independent RPM, token, daily, project, or model quotas. Configure fallback providers and their credentials if fallback is desired.
