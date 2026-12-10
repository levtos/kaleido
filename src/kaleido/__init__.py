import re
from importlib.metadata import version

VERSION = re.sub(r"b(\d+)$", r"-beta.\1", version("kaleido"))
