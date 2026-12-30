from bakelib import PythonSpace


class PlatformKitBakebook(PythonSpace):
    """Shared platform code: the Compose command, image pins and resource names."""


bakebook = PlatformKitBakebook()
