import json
from datetime import date
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from bake import Bakebook, command, console

from scripts.bakefile.errors import exit_on_error
from scripts.bakefile.measure import DockerProbe, SamplingError, measure
from scripts.bakefile.stages import Orchestrator, Stage

# the memory one stage of the chain may use, on a CI runner or a laptop
BUDGET_BYTES = 7_000_000_000


class MeasureMixin(Bakebook):
    """The `bake measure` commands of the root."""

    if TYPE_CHECKING:

        def _project(self) -> str: ...
        def e2e(
            self,
            logical_date: str,
            stage: Stage | None = None,
            orchestrator: Orchestrator = Orchestrator.bake,
        ) -> None: ...

    @command(name="measure")
    def measure_stage(
        self,
        stage: Annotated[Stage, typer.Argument(help="The stage to run and measure")],
        logical_date: Annotated[
            str, typer.Option(help="The logical date to run, as YYYY-MM-DD")
        ],
        out: Annotated[
            Path, typer.Option(help="Where the JSON measurement goes", dir_okay=False)
        ],
        budget_bytes: Annotated[
            int, typer.Option(help="Exit 1 when the total peak is above this")
        ] = BUDGET_BYTES,
    ) -> None:
        """Run `bake e2e STAGE` while sampling the memory of the Compose project's containers, and write the peaks to --out.

        Samples come about every 2 seconds, so a shorter peak can be missed. A stage that runs more than 15 seconds with no good sample exits 1 and writes nothing.

        `docker stats` leaves out inactive file cache but counts active cache, so the number errs high. dbt runs on the host, so its memory is not counted. A container without Compose labels is not counted.
        """
        if not out.parent.is_dir():
            console.error(
                f"the folder of --out does not exist: {out.parent}", markup=False
            )
            raise typer.Exit(1)
        workload = partial(self.e2e, logical_date=logical_date, stage=stage)
        if self.ctx.dry_run:
            workload()
            return
        with exit_on_error(SamplingError):
            peaks = measure(workload, DockerProbe(self._project()))
        if peaks.missed:
            console.warning(
                f"{len(peaks.missed)} memory samples failed, the last: {peaks.missed[-1]}",
                markup=False,
            )
        if not peaks.containers:
            console.error(
                "no container of the Compose project was sampled, so nothing was measured",
                markup=False,
            )
            raise typer.Exit(1)
        out.write_text(
            json.dumps(
                {
                    "stage": stage.value,
                    "logical_date": date.fromisoformat(logical_date).isoformat(),
                    "total_peak_bytes": peaks.total_peak_bytes,
                    "containers": peaks.containers,
                    "duration_seconds": peaks.duration_seconds,
                    "longest_gap_seconds": peaks.longest_gap_seconds,
                    "budget_bytes": budget_bytes,
                },
                indent=2,
            )
            + "\n"
        )
        summary = f"peak {peaks.total_peak_bytes:,} bytes of a budget of {budget_bytes:,}; wrote {out}"
        if peaks.total_peak_bytes > budget_bytes:
            console.error(f"over the budget: {summary}", markup=False)
            raise typer.Exit(1)
        console.echo(summary, highlight=False)
