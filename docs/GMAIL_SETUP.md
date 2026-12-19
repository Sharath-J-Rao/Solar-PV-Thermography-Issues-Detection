# Gmail delivery

Enable two-step verification and create a Google app password (if permitted by your Workspace administrator). Set these environment variables in the process environment used to launch SolarPV and its workers:

- SOLARPV_EMAIL_ENABLED=1
- SOLARPV_EMAIL_AUTO=1 (optional; defaults off)
- SOLARPV_SMTP_USER: Gmail sender address
- SOLARPV_SMTP_PASSWORD: Google app password, never commit it
- SOLARPV_EMAIL_TO: common mailbox, comma-separated if needed
- SOLARPV_EMAIL_MAX_MIB: raw attachment limit, default 10, maximum 20

Restart SolarPV. Open Settings > Integrations — Gmail and send a test email. Automatic delivery applies to completed georeferenced inference, not reviewed exports. Failed deliveries retry independently. Interrupted sends are marked uncertain after ten minutes; check the mailbox before retrying. Gmail app passwords may be unavailable under company policy. OAuth is not implemented. Do not expose the hosted API to untrusted users.
