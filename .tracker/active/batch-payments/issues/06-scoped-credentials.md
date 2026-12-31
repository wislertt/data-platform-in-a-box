# 06: Scoped, short-lived table credentials

Status: resolved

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

- [x] `heavy-run bake -C data-platform/undercurrents/platform/object-store test` and the same for `polaris` pass, with tests that: vended credentials write inside the table's location; the same credentials are refused in another table's location and in another bucket; `sa-spark`'s own user is refused outside `ecb/`; `sa-site` is refused in `raw`.
- [x] A second `bake up` reports no user, policy or grant change.
- [x] The store's root key is absent from the Polaris container: `docker inspect` on its environment, checked in a test that prints only pass or fail.
- [x] A reviewer other than the builder signs under Comments that no secret is printed or logged.

## Comments

- 2026-12-30, builder: built on `storage-credentials`; the last box is the reviewer's.
    - Final runs on `675c9ce`, in Docker on this computer: Polaris leaf 33 passed and 1 expected failure, object store leaf 55 passed, root `bake test` 222 passed, `tests/e2e` 11 passed. After it only two Polaris test files changed, for the leaf lint.
    - The Postgres leaf's Docker tests ran in CI only: 27 passed in `foreach-test` of [run 52715739126](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52715739126), on a squashed snapshot of ticket 07's branch with the same Postgres leaf. The run as a whole is red, for `foreach-lint` on those two Polaris test files.
    - First step, on RustFS 1.1.0 with `rc` 0.1.38: adding a user, a policy and an attachment twice exits 0, and the user and the policy read back the same after the second time. `rc` itself says "created successfully" both times, so the adapter compares what the store has with what it should have, and reports a change only for a difference.
    - RustFS has no roles and ignores the role ARN of AssumeRole. So there is no vending role: `sa-polaris` holds direct rights on the catalog's six buckets, and Polaris cuts each session down to one table. The catalog names no role ARN, so a catalog made by ticket 05 needs no change; an `up` over such a project, with a table in it, passed.
    - RustFS refuses AssumeRole only on an explicit Deny, so the users that vend nothing (`sa-spark`, `sa-site`) have one.
    - An expired credential, checked once by hand and not in a test, because the shortest life is 900 seconds: put and get worked at the start; 88 seconds after the end they gave `put refused InvalidAccessKeyId` and `get refused InvalidAccessKeyId`.
    - Vended write credentials hold `s3:DeleteObject`, so they can delete files inside their own table, also for a principal without `TABLE_DROP`.
    - For ticket 22's README debt list, the RustFS admin calls, all through `rc` in `object_store/rustfs/__init__.py`: `admin user list`, `add`, `enable` and `passwd`; `admin policy info`, `create` and `attach`.
    - `rc admin user add` takes a secret only as an argument, so it gets a random one made inside the container, and the real one follows over stdin.
    - Known limit: keys vended for a table named `raw.ecb` can delete landed files. That table's folder is `ecb/` of the raw bucket, where the daily job lands its files, and Polaris's write policy holds `s3:DeleteObject` on a table's whole folder. `sa-spark` cannot delete there as a store user. The strict expected failure `test_a_raw_table_cannot_delete_landed_files` shows it in Docker. The main chat (sable) decided on 2026-12-30 that the layout stays: no table of that name is planned, and only `sa-spark` could create it. Giving the `raw` namespace a location below the bucket's root, for example `tables/`, would close it.
    - A store user or policy removed from `platform.yaml` stays in the store and keeps its access: `up` only handles the users listed there. No principal is removed today; the first ticket that removes one has to delete its user too.
    - Outside "Owns": `up` in the Postgres leaf's `bakefile.py`, with a test. The review found that a dry run of `up` wrote to a running container in this ticket's two leaves; the Postgres leaf had the same fault, creating roles and databases, so it is fixed here with them.
    - New pin in the object store leaf's `images.yaml`: `rustfs-cli` (`rustfs/rc`), the tools image this ticket asks for.
- 2026-12-30, reviewer (Opus, not the builder): land once the Docker runs pass on `675c9ce`. Read `6d68de6` and the fixes in `675c9ce` against the ticket, the spec and the RustFS 1.1.0 and Polaris 1.9.1 sources: each user's policy, each secret from source to use, second run, upgrade and halfway stop. No secret is printed or logged on any path I read. Only `sa-polaris` may assume a role. Known limits: users removed from `platform.yaml` stay in the store, and `up` re-enables a disabled user.
- 2026-12-30, the whole CI on `57c2406`: [run 52718542061](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52718542061).
