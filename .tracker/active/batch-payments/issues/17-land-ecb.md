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

- [x] `heavy-run bake -C data-platform/producer/1-ingestion/batch-ingest test` passes, with tests that: for 2026-01-03 the newest `rate_date` is 2026-01-02; rows outside the 10-day window are left out; a rerun with the source gone still succeeds, from the stored file, and adds no row; a missing currency exits 1 and writes no table row; a malformed value exits 1.
- [x] The stored object is byte for byte what the server sent.
- [x] One manual run against the real API for 2026-01-02 works. The command and the row count are under Comments.

## Comments

- CI proves the first two boxes: [run 52715798418](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52715798418) on `a1c326c`, job `foreach-test`, ran this leaf's `bake test`: 67 passed, none skipped, `tests/test_ecb.py` and all of `tests/test_land_ecb.py` among them. `test` and `e2e` passed too. The run is red only for the Polaris leaf lint, fixed by `310adb4`. No local run of `bake test` or `tests/e2e`.
- The store answers `sa-spark` with `AccessDenied`, not 404, for a missing object under `raw/ecb/`, so `land-ecb` looks for the day's file by listing its key and lets every refusal fail (`test_a_refusal_by_the_store_is_not_taken_for_a_missing_file`).
- The answer is checked before it is stored, and a redirect is refused: see the spec's "ECB input" and "Further Notes". A stored file that fails the checks is named in the error; only the store's root user can delete it.
- Choices: a URL given to `--source` is the series URL, and the window is appended; a 4xx fails at once; the Spark side is its own `spark_job/land_ecb.py`, on ticket 09's `add_day` and `mounts`.
- Outside the hello files, beyond new ECB files: ticket 09's `land_oltp` now starts Spark through `_spark_land`, which `land_ecb` shares; `object-store` moved from a dev to a runtime dependency (`pyproject.toml`, `uv.lock`).
- The manual run against the real API, on a CI runner ([run 52873462610](https://github.com/wislertt/data-platform-in-a-box/actions/runs/52873462610), on `19b9bc0`): `bake land-ecb --logical-date 2026-01-02 --loaded-at 2026-12-30T12:00:00+00:00` exited 0 and added 24 rows to `raw.ecb_fx_rates`: CHF, GBP, JPY and USD for each of the 6 rate dates from 2025-12-23 to 2026-01-02.
- Reviewed by a legate reviewer (Claude Opus 5.6), 2026-12-30: b10486f in full, then b10486f..cf1424b and the bakefile.py resolution in 322e9e7 by reading. Verdict: land once the final Docker runs pass; all six findings closed.
