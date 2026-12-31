# Small leftovers of the batch payments review

Status: needs-triage

Duplicates:

- Trino start and stop logic: `scripts/bakefile/mixins/query.py` (`query_trino`) and `_trino_runs_as`, `_trino_running` in the root `bakefile.py`.
- The `<name>-local-secret` rule is written in five leaves: batch-ingest, object-store, postgres, polaris and payments-service.
- The running-services query: `running_services` in `scripts/bakefile/stages.py` and `service_running` in `platform_kit/compose.py`.
- The `HostCatalog` test helper: in the batch-ingest and the polaris tests.
- The `start-capture` and `redact` steps: in `e2e.yml` and `long-run.yml`.

Locks:

- The Trino query lock is in the temp folder, while the handoff lock is in `~/.local/state`.
- Two `bake e2e` runs on one Compose project may stop each other's core. Not reproduced.

Accepted limits, unless someone says otherwise:

- A user removed from `platform.yaml` keeps its login and access in Polaris and the object store, and `up` turns a disabled store user back on. The first ticket that removes a user deletes it too.
- `bake state rollback` and `reset` do not check which Compose project a snapshot came from, so a rollback works on an unreadable one.
- Ctrl-C right after a delete on the release can leave it unreported; `bake state list` shows the truth.
- A stored ECB file that fails its checks is deleted only with the store's root login.
- Rerunning a date with no payments may add an empty Iceberg snapshot.
- Airflow runs on the host, so the memory check does not count it. Measure it once it has a scheduler.
- The stub in `measure.py` that names `orchestrator` is there for the type checker.

Not proven:

- The 30-day memory proof did not look for OOM-killed containers.
- The fix for a killed simulator keeping its lock was partly reasoned, not measured.

Other:

- The `uv sync` before a leaf's first `bake` in the tests works around [wislertt/bakefile#324](https://github.com/wislertt/bakefile/issues/324).
- `scripts/bakefile/leaf_scaffold.py:75-78` tells a new leaf under `data-platform/consumer/` to exclude all of `data-platform/consumer` from ty and deptry. Fix before the first Python leaf there.
