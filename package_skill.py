"""Build the standalone skill and Codex plugin with Python 3."""
import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
NAME = "product-doctor"
VERSION = "0.10.0-preview.1"
FILES = (
    "SKILL.md", "INSTALL.md", "agents/openai.yaml", "scripts/enable.py",
    "scripts/progress.py", "references/progress.md",
    "scripts/sync_lessons.py", "references/corrections.md", "references/lessons.md",
    "scripts/verified_push.py", "references/verified-push.md",
    "scripts/verified_release.py", "references/verified-release.md",
    "references/development.md", "references/verification.md", "references/review.md",
    "references/integrations.md", "references/walkthrough.md", "references/github-writing.md",
    "references/github-build-or-reuse/github-evidence.md",
    "references/github-build-or-reuse/LICENSE", "references/github-build-or-reuse/NOTICE.md",
)


def build(dest, plugin=False):
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / (NAME + ("-plugin" if plugin else "") + ".zip")
    prefix = ("skills/" if plugin else "") + NAME + "/"
    files = {prefix + path: (ROOT / path).read_bytes() for path in FILES}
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
    for is_plugin in (False, True):
        print(build(folder, is_plugin))
