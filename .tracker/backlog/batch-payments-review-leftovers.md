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
