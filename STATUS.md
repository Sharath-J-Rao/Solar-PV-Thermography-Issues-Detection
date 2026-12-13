# Current status — Solar PV Thermography Detection App 2.1.10.71

## Source baseline

The active code on `main` declares version **2.1.10.71**. It preserves the 41-class thermal taxonomy, four protected masks and their training algorithms, YOLO26-OBB workflows, saved thermal preprocessing defaults, and desktop behavior. M-01 and M-02 are explicitly excluded; P12 and P13 were skipped at user direction.

Recently committed source work covers F-06 tile-profile preselection, H-01 Docker disk-backed temporary storage, H-02 default automatic ONNX provider selection, H-05 anomaly copy output and conservative retention, P15 bounded resumable upload concurrency, the hosted AI Co-Pilot flag, and historical PDF archiving. Full Windows/Linux/Docker/accelerator acceptance is **not yet certified** on the current head. Do not interpret individual successful commits or earlier CI runs as release acceptance.

Current handover: `docs/AUDIT_HANDOVER.md`. Active implementation log: `docs/IMPLEMENTATION_LOG_v2.1.10.70.md`. Active validation must be checked against GitHub Actions at the exact target commit before distributing a ZIP.

## Historical records

Historical release notes and audits remain in `docs/history/release-logs/`. Three bulky audit reference PDFs were preserved in Git branch [archive/audit-pdf-references-2026-12](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/tree/archive/audit-pdf-references-2026-12/docs/history/reference) and removed from the active release tree. They remain reference material, not implementation evidence.
