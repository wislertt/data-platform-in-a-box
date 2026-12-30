# 06: Scoped, short-lived table credentials

Status: ready-for-agent

Blocked by: 05

Size: about 500 lines

Risk: high: secrets and access

**Goal:** Polaris hands each engine short-lived credentials for one table's location, and the root key from ticket 05 is gone.

**Owns:** `data-platform/undercurrents/platform/object-store/**`, `data-platform/undercurrents/platform/polaris/**`.

**First step, before anything else:** prove on RustFS 1.1.0 that adding a user, a policy and an attachment twice works and that the second run reports no change. If it does not, write what happened under Comments, set `Status: needs-info` and stop. Do not work around it.

**Build:**

- Store users and policies of the spec, made by the object store leaf's `up` through the RustFS adapter, with the `rc` image as a tools service.
- `sa-polaris` may assume the vending role. Polaris's catalog uses it, and engines get vended credentials.
- `.aws/config` gains the profiles `sa-spark` and `sa-site`. The default profile stays for `bake console` and bucket creation.
- RustFS-specific code stays in its adapter.

**Port:** `undercurrents/platform/stores/rustfs/adapter.py` (102 lines), the `store-cli` service of `stores/rustfs/compose.yaml`, the policies in `core/platform_core.py`, the STS items of `tests/conformance/test_object_store.py`, all on `origin/backup/p0-foundations`.

**Tests, at which seam:** S3 and the Iceberg REST catalog, with the credentials an engine would hold.

**Acceptance:**

- [ ] `heavy-run bake -C data-platform/undercurrents/platform/object-store test` and the same for `polaris` pass, with tests that: vended credentials write inside the table's location; the same credentials are refused in another table's location and in another bucket; `sa-spark`'s own user is refused outside `ecb/`; `sa-site` is refused in `raw`.
- [ ] A second `bake up` reports no user, policy or grant change.
- [ ] The store's root key is absent from the Polaris container: `docker inspect` on its environment, checked in a test that prints only pass or fail.
- [ ] A reviewer other than the builder signs under Comments that no secret is printed or logged.

## Comments
