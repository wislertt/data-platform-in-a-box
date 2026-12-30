from bake import command
from bakelib import PythonSpace


class PostgresBakebook(PythonSpace):
    """The platform's Postgres: the databases Polaris and the payments service use."""

    @command()
    def up(self) -> None:
        """Does nothing yet: ticket 04 starts Postgres here."""

    @command()
    def down(self) -> None:
        """Does nothing yet: ticket 04 stops Postgres here."""


bakebook = PostgresBakebook()
