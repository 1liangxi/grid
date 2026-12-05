# Audit remediation: F05 / F08

This branch is intentionally limited to two runtime-safety findings from the 2026-09-07 audit.

- F05: a competing process must not delete a just-created but not-yet-populated PID lock. Incomplete/corrupt lock ownership now fails closed rather than being treated as stale.
- F08: the legacy `--full-snapshot` path does not share the default live risk-check path, so it is now diagnostics/dry-run only. Live execution must use the default low-frequency path.

No strategy signal, threshold, capital, leverage, canonical evidence, market data, or live configuration is changed.
