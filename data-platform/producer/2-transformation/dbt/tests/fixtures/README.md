# Fixtures

`raw/` holds the four `raw` tables for the logical dates 2026-01-01 to 01-04, one CSV per table. `tests/unit/` loads them one day at a time.

- Cards and merchants change on days 2, 3 and 4, one of each. `card_000003` and `mer_000003` never change.
- Each day has a payment at `00:00:00Z`, and days 1 to 3 have one at `23:59:59.999999Z` on the card and merchant that change the next day.
- The exchange rates are the European Central Bank's euro reference rates, series `EXR.D.USD+GBP+CHF+JPY.EUR.SP00.A` of the [ECB data API](https://data-api.ecb.europa.eu/service/data/EXR/D.USD+GBP+CHF+JPY.EUR.SP00.A?startPeriod=2025-12-30&endPeriod=2026-01-05&format=csvdata), fetched on 2026-12-30.
- Each day also holds the next rate published after it (01-02 for day 1, 01-05 for days 2 to 4). `land-ecb` never keeps such a row: it is there to prove that a day does not use it.
