"""A core of a test's own: the object store, Postgres and Polaris, started by the root's `bake up`."""

import os
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from helpers import LEAF
from object_store import DEFAULT_OBJECT_STORE, StoreCompose, get_store
from platform_kit.compose import Compose
from platform_kit.images import env_file
from polaris import PolarisCompose
from polaris import local_secret as polaris_secret
from postgres import PIN_FILE as POSTGRES_PIN_FILE
from postgres import PostgresCompose
from postgres.compose import COMPOSE_FILE as POSTGRES_COMPOSE_FILE
from pyiceberg.catalog.rest import RestCatalog
from pyiceberg.exceptions import NoSuchTableError
from pyiceberg.io import FileIO
from pyiceberg.typedef import EMPTY_DICT, Properties

REPO = LEAF.parents[3]
TABLES = ("oltp_payments", "oltp_cards", "oltp_merchants")


class HostCatalog(RestCatalog):
    """Polaris names the store by its in-network address; this computer reaches it on a published port."""

    host_s3_endpoint = ""

    def _load_file_io(
        self, properties: Properties = EMPTY_DICT, location: str | None = None
    ) -> FileIO:
        return super()._load_file_io(
            {**properties, "s3.endpoint": self.host_s3_endpoint}, location
        )


@dataclass(frozen=True)
class Core:
    project: str
    aws_config: Path

    @classmethod
    def new(cls) -> Core:
        project = f"dpbox-test-{uuid.uuid4().hex[:6]}"
        # keeps test runs from rewriting the developer's own .aws/config
        return cls(project, Path(tempfile.gettempdir()) / f"{project}-aws" / "config")

    @property
    def spark_container(self) -> str:
        return f"{self.project}-spark"

    def _bake_env(self) -> dict[str, str]:
        kept = {
            k: v
            for k, v in os.environ.items()
            if k != "VIRTUAL_ENV" and not k.startswith("AWS_")
        }
        return kept | {
            "COMPOSE_PROJECT_NAME": self.project,
            "LOCAL_AWS_CONFIG": str(self.aws_config),
        }

    def root_bake(self, *args: str) -> None:
        result = subprocess.run(
            ["bake", *args],
            cwd=REPO,
            env=self._bake_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    def start_land_oltp(
        self, logical_date: str, loaded_at: str, out: IO[str]
    ) -> subprocess.Popen[str]:
        return subprocess.Popen(
            ["bake", "land-oltp", "--logical-date", logical_date]
            + ["--loaded-at", loaded_at],
            cwd=LEAF,
            env=self._bake_env(),
            stdout=out,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def land_oltp(self, logical_date: str, loaded_at: str) -> tuple[int, str]:
        """The leaf's command: its exit code and everything it printed, Spark's log included."""
        with tempfile.TemporaryFile("w+") as out:
            code = self.start_land_oltp(logical_date, loaded_at, out).wait(timeout=900)
            out.seek(0)
            return code, out.read()

    def psql(self, sql: str, user: str = "sa_payments") -> str:
        return PostgresCompose(self.project).psql(
            sql, "--tuples-only", "--no-align", database="payments", user=user
        )

    def hold_table(self, table: str) -> subprocess.Popen[str]:
        """A session that locks `table` against reads until `release_table`."""
        compose = Compose(
            self.project, POSTGRES_COMPOSE_FILE, env_file(POSTGRES_PIN_FILE)
        )
        holder = subprocess.Popen(
            compose.command(
                "exec", "-T", "postgres", "psql", "--no-psqlrc", "--quiet",
                "--username", "postgres", "--dbname", "payments",
            ),
            env=PostgresCompose(self.project).env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )  # fmt: skip
        assert holder.stdin
        holder.stdin.write(
            f"begin;\nlock table {table} in access exclusive mode;\nselect pg_sleep(900);\n"
        )
        holder.stdin.close()
        return holder

    def table_is_held(self, table: str) -> bool:
        held = self.psql(
            f"select count(*) from pg_locks where relation = '{table}'::regclass"
            " and mode = 'AccessExclusiveLock' and granted;",
            user="postgres",
        )
        return held.strip() == "1"

    def release_table(self, holder: subprocess.Popen[str]) -> None:
        self.psql(
            "select pg_terminate_backend(pid) from pg_stat_activity"
            " where query like 'select pg_sleep%';",
            user="postgres",
        )
        holder.wait(timeout=60)

    def catalog(self) -> HostCatalog:
        """The catalog as `sa-spark` reaches it, with the storage credentials Polaris vends."""
        store = get_store(os.environ.get("OBJECT_STORE", DEFAULT_OBJECT_STORE))
        url = PolarisCompose(self.project).url()
        rest = HostCatalog(
            "sa-spark",
            uri=f"{url}/api/catalog",
            warehouse="pay",
            credential=f"sa-spark:{polaris_secret('sa-spark')}",
            scope="PRINCIPAL_ROLE:ALL",
            **{
                "oauth2-server-uri": f"{url}/api/catalog/v1/oauth/tokens",
                "header.X-Iceberg-Access-Delegation": "vended-credentials",
            },
        )
        rest.host_s3_endpoint = (
            f"http://{StoreCompose(self.project, store).s3_address()}"
        )
        return rest

    def rows(self, table: str) -> list[dict[str, Any]]:
        """The rows of `raw.<table>`, none when the table is not there."""
        try:
            loaded = self.catalog().load_table(("raw", table))
        except NoSuchTableError:
            return []
        return loaded.scan().to_arrow().to_pylist()

    def snapshots(self) -> dict[str, list[int]]:
        """Every commit of each raw table that exists."""
        catalog = self.catalog()
        return {
            name[-1]: [s.snapshot_id for s in catalog.load_table(name).snapshots()]
            for name in catalog.list_tables("raw")
        }

    def docker(self, *args: str) -> str:
        result = subprocess.run(
            ["docker", *args], capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stderr
        return result.stdout
