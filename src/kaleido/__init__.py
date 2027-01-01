import re
from importlib.metadata import version


def display_version(python_version: str) -> str:
    python_version = re.sub(r"b(\d+)$", r"-beta.\1", python_version)
    return re.sub(r"rc(\d+)$", r"-rc.\1", python_version)


VERSION = display_version(version("kaleido"))
