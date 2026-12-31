"""Ticket 10's memory proof: the real core, 30 landed days, then Trino and the toy dbt project, under the sampler.

From the repo root: `heavy-run uv run python .tracker/archive/batch-payments/research/memory_proof.py OUT`.
Needs Docker and the leaves' environments (`uv sync --all-groups --all-extras` in each). OUT gets each
step's output, every sample and result.json; the Compose project it makes is removed at the end.
"""

import json
import os
import subprocess
import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
DBT_LEAF = REPO / "data-platform/producer/2-transformation/dbt"
INGEST_LEAF = REPO / "data-platform/producer/1-ingestion/batch-ingest"
sys.path[:0] = [str(REPO), str(DBT_LEAF / "tests" / "chain")]

import helpers  # ty: ignore[import-not-found]  # deptry: ignore[DEP001]

from scripts.bakefile.measure import DockerProbe, measure
from scripts.bakefile.mixins.measure import BUDGET_BYTES

FIRST_DAY = date(2026, 1, 1)
DAYS = 30
PAYMENTS = 1000

# the spec's "Simulator" population, filled with SQL
POPULATION = """
insert into customer
    select 'cus_' || lpad(i::text, 6, '0'), (array['DE','FR','GB','CH','JP'])[1 + i % 5],
        'Europe/Berlin', '2025-12-31 00:00+00', '2025-12-31 00:00+00'
    from generate_series(1, 500) i;
insert into card
    select 'card_' || lpad(i::text, 6, '0'), 'cus_' || lpad((1 + i % 500)::text, 6, '0'),
        (array['visa','mastercard'])[1 + i % 2], lpad((i % 10000)::text, 4, '0'), 'active',
        '2025-12-31 00:00+00', '2025-12-31 00:00+00'
    from generate_series(1, 800) i;
insert into merchant
    select 'mer_' || lpad(i::text, 6, '0'), 'Merchant ' || i, (array['low','medium','high'])[1 + i % 3],
        'DE', 'Europe/Berlin', '2025-12-31 00:00+00', '2025-12-31 00:00+00'
    from generate_series(1, 200) i;
"""


def day_sql(number: int) -> str:
    """One day in one transaction: one card and one merchant change after the first, then the payments."""
    day = FIRST_DAY + timedelta(number - 1)
    start = f"timestamptz '{day} 00:00:00+00'"
    changes = (
        POPULATION
        if number == 1
        else f"""
update card set status = case status when 'active' then 'blocked' else 'active' end, updated_at = {start}
    where card_id = 'card_{number:06}';
update merchant set risk_category = case risk_category when 'low' then 'medium' when 'medium' then 'high' else 'low' end,
    updated_at = {start} where merchant_id = 'mer_{number:06}';
"""
    )
    return f"""begin;
{changes}
insert into payment
    select 'pay_{day:%Y%m%d}_' || lpad((i + 1)::text, 6, '0'), c.card_id,
        'mer_' || lpad((1 + (i + {number - 1}) % 200)::text, 6, '0'),
        case i % 5 when 4 then 100 + i else (1 + i % 500) + 0.25 end,
        (array['EUR','USD','GBP','CHF','JPY'])[1 + i % 5],
        case when c.status = 'blocked' or i % 33 = 32 then 'declined' else 'approved' end,
        case when c.status = 'blocked' then 'card_blocked' when i % 33 = 32 then 'insufficient_funds' end,
        {start} + i * interval '86 seconds', {start} + i * interval '86 seconds'
    from generate_series(0, {PAYMENTS - 1}) i
    join card c on c.card_id = 'card_' || lpad((1 + i * 7 % 800)::text, 6, '0');
insert into simulated_day values ('{day}', 1, {PAYMENTS}, false);
commit;
"""


@dataclass
class RecordingProbe:
    """The real probe, keeping every sample on disk, so a failed step still leaves its numbers."""

    probe: DockerProbe
    log: Path
    step: str

    def memory(self) -> dict[str, int]:
        sample = self.probe.memory()
        with self.log.open("a") as out:
            out.write(json.dumps({"step": self.step, "memory": sample}) + "\n")
        return sample


@dataclass
class Proof:
    chain: helpers.Chain
    out: Path
    steps: list[dict]

    def docker(self, *args: str, stdin: str = "") -> str:
        result = subprocess.run(
            ["docker", *args], input=stdin, capture_output=True, text=True, check=False
        )
        if result.returncode:
            raise RuntimeError(f"docker {args[0]}: {result.stderr.strip()}")
        return result.stdout

    def psql(self, sql: str) -> str:
        [container] = self.docker(
            "ps", "--quiet",
            "--filter", f"label=com.docker.compose.project={self.chain.project}",
            "--filter", "label=com.docker.compose.service=postgres",
        ).split()  # fmt: skip
        return self.docker(
            "exec", "-i", container, "psql", "--no-psqlrc", "--quiet", "--tuples-only",
            "--no-align", "--set", "ON_ERROR_STOP=1",
            "--username", "sa_payments", "--dbname", "payments",
            stdin=sql,
        )  # fmt: skip

    def step(self, phase: str, name: str, workload: Callable[[], object]) -> bool:
        """Run one step under the sampler and record it; a failure is recorded and the run goes on."""
        record: dict = {"phase": phase, "step": name, "error": None}
        output: list[str] = []

        def run() -> None:
            try:
                output.append(str(workload() or ""))
            except Exception:  # noqa: BLE001
                record["error"] = traceback.format_exc()

        probe = RecordingProbe(
            DockerProbe(self.chain.project), self.out / "samples.jsonl", name
        )
        try:
            peaks = measure(run, probe)
        except Exception as error:  # noqa: BLE001
            record["sampling_error"] = str(error)
        else:
            record |= {
                "total_peak_bytes": peaks.total_peak_bytes,
                "containers": peaks.containers,
                "duration_seconds": peaks.duration_seconds,
                "longest_gap_seconds": peaks.longest_gap_seconds,
                "missed_samples": [str(x) for x in peaks.missed],
            }
        number = len(self.steps) + 1
        (self.out / f"step-{number:02}-{name}.log").write_text(
            "".join(output) + (record["error"] or "")
        )
        self.steps.append(record)
        (self.out / "result.json").write_text(json.dumps(self.steps, indent=2) + "\n")
        ok = not record["error"] and "sampling_error" not in record
        print(
            f"{number:02} {name}: {'ok' if ok else 'FAILED'} {record.get('total_peak_bytes')}",
            flush=True,
        )
        return ok

    def land(self, phase: str, number: int) -> None:
        day = FIRST_DAY + timedelta(number - 1)
        try:
            self.psql(day_sql(number))
        except Exception:  # noqa: BLE001
            print(f"filling {day} failed:\n{traceback.format_exc()}", flush=True)
        self.step(
            phase,
            f"land-{day}",
            lambda: self.chain.bake(
                "land-oltp",
                "--logical-date", day.isoformat(),
                "--loaded-at", f"{day}T23:00:00+00:00",
                cwd=INGEST_LEAF,
            ),
        )  # fmt: skip

    def landed_equals_postgres(self) -> str:
        sql = "select currency, count(*), sum(amount) from {} group by currency order by currency"
        source = self.psql(sql.format("payment"))
        [raw] = self.chain.query(sql.format("raw.oltp_payments"))
        found = "".join(f"{c}|{n}|{float(s):.2f}\n" for c, n, s in raw)
        if found.split() != source.split():
            raise AssertionError(f"raw differs from Postgres:\n{found}\n{source}")
        return found

    def run(self) -> None:
        if not self.step("core", "core-up", self.chain.core_up):
            return
        self.psql((INGEST_LEAF / "tests" / "oltp.sql").read_text())
        for number in range(1, DAYS + 1):
            self.land("spark", number)
        self.step("trino", "trino-up-sa-spark", lambda: self.chain.trino_up("sa-spark"))
        self.step(
            "trino", "toy-source", lambda: self.chain.query(*helpers.toy_cards_sql())
        )
        self.step("trino", "trino-up-sa-dbt", lambda: self.chain.trino_up("sa-dbt"))
        for day in ("2026-01-01", "2026-01-02", "2026-01-03"):
            self.step(
                "trino",
                f"toy-dbt-{day}",
                lambda day=day: self.chain.dbt_build_ok(helpers.TOY_PROJECT, day),
            )
        self.step("trino", "raw-equals-postgres", self.landed_equals_postgres)
        self.step(
            "trino",
            "join-30-days",
            lambda: self.chain.query(
                "select p._logical_date, m.risk_category, p.currency, count(*), sum(p.amount),"
                " count(distinct c.customer_id) from raw.oltp_payments p"
                " join raw.oltp_cards c on c.card_id = p.card_id and c._logical_date = p._logical_date"
                " join raw.oltp_merchants m on m.merchant_id = p.merchant_id and m._logical_date = p._logical_date"
                " group by 1, 2, 3 order by 1, 2, 3",
                "select count(*) from (select row_number() over (partition by card_id order by created_at) n"
                " from raw.oltp_payments) where n = 1",
            ),
        )
        # not part of the ticket's proof: a later day's Spark while the last run's Trino still stands
        self.land("spark-beside-trino", DAYS + 1)

    def summary(self) -> bool:
        """Print each phase's peaks; true when every step passed within the budget."""
        for phase in dict.fromkeys(x["phase"] for x in self.steps):
            steps = [x for x in self.steps if x["phase"] == phase and "containers" in x]
            if not steps:
                continue
            services = sorted({s for x in steps for s in x["containers"]})
            print(
                f"{phase}: total {max(x['total_peak_bytes'] for x in steps):,},"
                f" longest gap {max(x['longest_gap_seconds'] for x in steps)} s,"
                f" {sum(x['duration_seconds'] for x in steps):.0f} s; "
                + ", ".join(
                    f"{s} {max(x['containers'].get(s, 0) for x in steps):,}"
                    for s in services
                )
            )
        failed = [x["step"] for x in self.steps if x["error"] or "sampling_error" in x]
        total = max((x.get("total_peak_bytes", 0) for x in self.steps), default=0)
        print(f"total peak {total:,} of {BUDGET_BYTES:,}; failed steps: {failed}")
        return not failed and total <= BUDGET_BYTES


def main() -> None:
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    for old in ("samples.jsonl", "result.json"):
        (out / old).unlink(missing_ok=True)
    os.environ["ENV"] = "d"
    proof = Proof(helpers.Chain(helpers.new_project(), out), out, [])
    info = proof.docker(
        "info", "--format",
        "{{.MemTotal}} bytes, {{.NCPU}} CPUs, {{.OperatingSystem}}, Engine {{.ServerVersion}}",
    )  # fmt: skip
    print(f"project {proof.chain.project}; Docker: {info.strip()}", flush=True)
    try:
        proof.run()
    finally:
        passed = proof.summary()
        subprocess.run(
            ["docker", "rm", "--force", f"{proof.chain.project}-spark"],
            capture_output=True,
            check=False,
        )
        proof.chain.down("--volumes")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
