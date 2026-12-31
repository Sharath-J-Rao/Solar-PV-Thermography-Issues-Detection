# CP0295 — Safe backend restart

Safe desktop backend restart; 16 targeted restart/startup/proxy tests passed. Live same-port restart requires initial manual launcher activation; not yet runtime verified.

Open Project Maintenance. Restart is administrator-only, requires confirmation, refuses active jobs, uses graceful shutdown and a desktop launcher supervisor with reserved exit code 75. Rebinds port 8765, keeping the tunnel endpoint stable. The existing launcher must be closed and relaunched once to activate supervision. Hosted or unsupervised instances disable the button. QGIS unchanged.
