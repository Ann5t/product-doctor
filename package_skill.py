"""Build the standalone skill and Codex plugin with Python 3."""
import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from proofs.check import require_current
from scripts.manifest import FILES

ROOT = Path(__file__).resolve().parent
NAME = "product-doctor"
VERSION = "0.13.0-preview.1"


def build(dest, plugin=False):
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / (NAME + ("-plugin" if plugin else "") + ".zip")
    prefix = ("skills/" if plugin else "") + NAME + "/"
    payload = {path: (ROOT / path).read_bytes() for path in FILES}
    require_current(payload)
    files = {prefix + path: data for path, data in payload.items()}
    if plugin:
        metadata = dict(name=NAME, version=VERSION, skills="./skills/",
                        description="Plan, build and verify software around real user tasks.")
        files[".codex-plugin/plugin.json"] = json.dumps(metadata, indent=2).encode()
    with ZipFile(out, "w", ZIP_DEFLATED) as package:
        for path, data in files.items():
            package.writestr(path, data)
    with ZipFile(out) as package:
        if set(package.namelist()) != set(files) or any(
            package.read(path) != data for path, data in files.items()
        ):
            raise ValueError(f"Package verification failed: {out}")
    return out


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("dist")
    try:
        for is_plugin in (False, True):
            print(build(folder, is_plugin))
    except ValueError as exc:
        sys.exit(str(exc))
