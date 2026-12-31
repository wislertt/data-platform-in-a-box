# bake_ok joins stderr into stdout

- **Automated checks**: `bake_ok` in `data-platform/undercurrents/platform/object-store/tests/helpers.py` returns stdout and stderr joined, so a notice on stderr breaks `json.loads`.

Seen: 2026-12-23
