# `land-ecb` for today keeps a file without today's rate

Status: needs-triage

`land-ecb` for today's logical date, run before the ECB publishes, stores a file without that day's rate. A stored file is never replaced (`day_file` in `batch_ingest/ecb.py`), so no rerun fetches the rate.

Must be fixed before a daily schedule exists.
