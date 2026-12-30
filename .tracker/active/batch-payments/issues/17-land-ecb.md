# 17: ECB rates into raw

Status: ready-for-agent

Blocked by: 09

Size: about 400 lines

Risk: low

**Goal:** `land-ecb` stores the ECB answer as received and lands its rates in `raw.ecb_fx_rates`.

**Owns:** `data-platform/producer/1-ingestion/batch-ingest/**`, except the hello files.

**Build:** the spec's "ECB input and its weekend rule". The host job fetches and stores the file as the store user `sa-spark`, then hands the file to the Spark job of ticket 09 as a read-only mount. The request names no person, project or address. A network failure is retried twice, then exits 1.

**Port:** nothing.

**Tests, at which seam:** the leaf's command with `--source` set to a small file in the leaf's `tests/`, and to a local HTTP server for the fetch path. No test reaches the internet.

**Acceptance:**

- [ ] `heavy-run bake -C data-platform/producer/1-ingestion/batch-ingest test` passes, with tests that: for 2026-01-03 the newest `rate_date` is 2026-01-02; rows outside the 10-day window are left out; a rerun with the source gone still succeeds, from the stored file, and adds no row; a missing currency exits 1 and writes no table row; a malformed value exits 1.
- [ ] The stored object is byte for byte what the server sent.
- [ ] One manual run against the real API for 2026-01-02 works. The command and the row count are under Comments.

## Comments
