"""List checks for the reader to choose from. Look up only explicit IDs."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

TABLE = Path(__file__).resolve().parents[1] / "references/lessons.md"
HEADER = "| 适用情形 | 下次先查 | 如何复验 |\n| --- | --- | --- |\n"


def catalog(text=None):
    raw = TABLE.read_text(encoding="utf-8") if text is None else text
    if raw.count(HEADER) != 1:
        raise ValueError("经验表格式不符")
    rows = {}
    for line in raw.split(HEADER)[1].splitlines():
        when, check, verify = line.removeprefix("| ").removesuffix(" |").split(" | ")
        key = hashlib.sha256(when.encode()).hexdigest()[:10]
        if key in rows or not all((when, check, verify)):
            raise ValueError("经验编号重复或字段缺失")
        rows[key] = dict(id=key, when=when, check=check, verify=verify)
    return rows


def index(rows):
    return {key: row["when"] for key, row in rows.items()}


def selected(rows, key):
    if not isinstance(key, str) or key not in rows:
        raise ValueError("请从 lessons.py 列出的经验中选择有效编号")
    return rows[key]


def main():
    parser = argparse.ArgumentParser(description="列出经验目录，按编号读取原表。不上传任务内容")
    parser.add_argument("ids", nargs="*", help="经验编号，可指定多个。省略时列目录")
    args = parser.parse_args()
    try:
        rows = catalog()
        result = [selected(rows, key) for key in args.ids] if args.ids else index(rows)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        print(f"{exc}。可直接读 references/lessons.md", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
