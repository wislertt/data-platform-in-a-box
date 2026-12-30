from bake import command
from bakelib import PythonSpace


class PolarisBakebook(PythonSpace):
    """The platform's Iceberg REST catalog: Apache Polaris and its catalog setup."""

    @command()
    def up(self) -> None:
        """Does nothing yet: ticket 05 starts Polaris here."""

    @command()
    def down(self) -> None:
        """Does nothing yet: ticket 05 stops Polaris here."""


bakebook = PolarisBakebook()
