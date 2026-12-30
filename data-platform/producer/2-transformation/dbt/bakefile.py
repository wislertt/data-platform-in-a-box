from bakelib import PythonSpace


class DbtBakebook(PythonSpace):
    """The dbt project that turns raw tables into staging, dimension, fact and mart tables."""


bakebook = DbtBakebook()
