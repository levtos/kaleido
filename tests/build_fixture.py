"""Build disposable packages for a real host, without a plugin repository."""

import json
import sys
import zipfile
from pathlib import Path


def build(
    path: Path,
    version: str,
    broken: bool = False,
    name: str = "probe",
    *,
    sdk: str | None = None,
    repository: str = "Levtos/probe",
) -> None:
    root = Path(__file__).parents[1] / "examples/plugin-synthetic"
    manifest = json.loads((root / "manifest.json").read_bytes())
    manifest.update(id=name, version=version)
    if sdk is not None:
        manifest["sdk_version"] = sdk
    details = {
        "name": "Probe",
        "description": "Ein Beispiel für den Test.",
        "changes": "Neue Anzeige.",
        "repository": repository,
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("kaleido.json", json.dumps(details))
        for file in sorted(
            [
                *root.glob("src/**/*.py"),
                *root.glob("migrations/*.sql"),
                root / "pyproject.toml",
            ]
        ):
            archive.writestr(
                file.relative_to(root).as_posix(),
                b"raise RuntimeError()"
                if broken and file.suffix == ".py"
                else file.read_bytes(),
            )


if __name__ == "__main__":
    build(Path(sys.argv[1]), sys.argv[2], len(sys.argv) > 3)
