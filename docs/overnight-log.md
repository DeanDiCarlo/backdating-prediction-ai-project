# Overnight run log, 2026-12-01 to 2026-12-02 (America/New_York)

Admin decisions for the held-out run described in `overnight-run-plan.md`.

- 21:28 Preflight: Windows standby timeout reads 0 on AC and battery (set by Dean), Ollama 0.40.19 up, GPU 39 C.
  Held-out packet copied to the laptop, SHA-256 matches the VM copy: 425 issuers, 3,346 pairs, 3,279 with a passage to
  read, no issuer shared with the first 100.
- 21:37 Phase 1 (masked) started. About 3.8 s per reading over the first 26.
- 21:39 Heartbeat failed to commit: the laptop clone has no git identity. Restarted with Dean's name and email passed
  as environment variables; no git config was changed. First status pushed to `devin/overnight-status`.
- 21:39 The automatic hand-off from masked to named does not work (the time check was evaluated at launch). The admin
  starts named by hand if masked finishes with at least 4.5 hours left.
- 21:42 Observer session started; admin checks every 30 minutes from 22:15.
