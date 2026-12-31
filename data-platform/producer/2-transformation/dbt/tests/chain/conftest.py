from collections.abc import Iterator

import pytest
from helpers import Chain, fixture_sql, new_project, toy_cards_sql


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "chain: runs dbt on the real core and Trino, and needs Docker"
    )


@pytest.fixture(scope="session")
def chain(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Chain]:
    """A core on empty volumes with every day landed in `raw`, and Trino running as `sa-dbt`."""
    chain = Chain(new_project(), tmp_path_factory.mktemp("chain"))
    try:
        chain.core_up()
        # `sa-dbt` cannot write `raw`
        chain.trino_up("sa-spark")
        chain.query(
            *toy_cards_sql(), *fixture_sql("oltp_cards"), *fixture_sql("oltp_merchants")
        )
        chain.trino_up("sa-dbt")
        yield chain
    finally:
        chain.down("--volumes")
