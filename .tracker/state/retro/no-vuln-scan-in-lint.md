# Lint runs no vulnerability scan

- **Automated checks**: `bake lint --all-tiers` runs no vulnerability scan, so `trivy-scan` in CI reports first (not re-checked on 2026-12-31).

Seen: 2026-12-23
