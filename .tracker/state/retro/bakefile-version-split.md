# Leaves can hold different bakefile versions

- **Automated checks**: nothing keeps the `uv.lock` files on one bakefile version; on 2026-12-31 the root, batch-ingest, object-store and mise held 0.0.156 and six newer leaves 0.0.160, with no failure seen.

Seen: 2026-12-23
