from bakelib import PythonSpace


class TrinoEngineBakebook(PythonSpace):
    """The platform's SQL engine: Trino over the Iceberg catalog."""


bakebook = TrinoEngineBakebook()
