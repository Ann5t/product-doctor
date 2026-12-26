"""Match deliveries to hard prerequisites and to each observed destination."""

import hashlib
import os
from pathlib import Path

if __package__:
    from .verified_push import Stop
else:
    from verified_push import Stop


def require(ok, message):
    if not ok:
        raise Stop(message)


def receipts(event, paths):
    require(
        isinstance(event, dict) and not {"files", "lesson"}.intersection(event),
        "请用 --file 交由程序读取文件",
    )
    if not paths:
        return event
    require(event.get("op") in ("pass", "finish"), "--file 仅用于 pass 和 finish")
    files = []
    for path in paths:
        path = Path(path)
        require(
            path.is_file() and not path.is_symlink() and path.stat().st_size,
            "需提供已核对的非空文件",
        )
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for data in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(data)
        # Equal bytes at two promised destinations still require two inspections.
        location = hashlib.sha256(os.path.normcase(str(path.resolve())).encode("utf8")).hexdigest()
        files.append([path.name, digest.hexdigest(), location])
    require(len({f[2] for f in files}) == len(files), "同一文件只传一次")
    return dict(event, files=sorted(files))


def upstream(items, parents):
    """Walk hard requirements through intermediate steps. Ordering alone carries no evidence."""
    pending = list(parents)
    result = set()
    while pending:
        key = pending.pop()
        if key not in result:
            result.add(key)
            pending.extend(items[key].get("needs", []))
    return result


def versioned(items):
    return upstream(
        items,
        (
            k
            for k, v in items.items()
            if v.get("output") and v["kind"] != "idea" and v.get("state") != "withdraw"
        ),
    )


def check_delivery_build(items, key, build):
    """An explicit order-only boundary also separates its downstream release line."""
    if not items[key].get("output"):
        return

    def line(target):
        return {k for k in upstream(items, [target]) if items[k].get("after")}

    current = line(key)
    for other, previous in items.items():
        if (
            other != key
            and previous.get("output")
            and previous.get("state") == "pass"
            and line(other) == current
        ):
            require(
                previous.get("build") == build,
                f"交付物须与 {other} 同版。核实目标版本，独立发布线用 after 或分开登记",
            )


def check_files(items, row, files, derived=None):
    earlier = [
        f for key in upstream(items, row.get("needs", [])) for f in items[key].get("files", [])
    ]
    for name, digest, *location in files:
        matches = [f[1] for f in earlier if f[0].casefold() == name.casefold()]
        require(
            all(old == digest for old in matches),
            f"{name} 与前置验收的同名文件内容不同，请核实用户下载的实际文件",
        )
        # Old receipts did not distinguish derived outputs (e.g. CSV -> ZIP).
        # Never exempt a same-name mismatch, even when reopening an earlier job.
        if location and earlier and not any(f[1] == digest for f in earlier):
            require(derived, f"{name} 与前置文件内容不同。若为另行生成的产物，用 derived 说明转换")
            require(
                isinstance(derived, str) and any(c.isalnum() for c in derived),
                "请说明从前置文件到新产物的转换",
            )


def final_files(items, actual):
    expected = {
        tuple(f)
        for row in items.values()
        if row.get("state") == "pass"
        for f in row.get("files", [])
    }
    # Older receipts lack a location. Consume each exactly once, after exact matches.
    provided = {tuple(f) for f in actual}
    pending = expected - provided
    return all(len(f) == 2 for f in pending) and sorted(pending) == sorted(
        f[:2] for f in provided - expected
    )
