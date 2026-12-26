"""Match deliveries to hard prerequisites and to each observed destination."""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from . import policy, requirements
    from .verified_push import Stop
else:
    import policy
    import requirements
    from verified_push import Stop


def require(ok, message):
    if not ok:
        raise Stop(message)


def requires_file(row):
    """A remote result may also have a file to verify. Its submission stays remote."""
    return row.get("output") == "file" or bool(row.get("file_required"))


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
    return upstream(items, requirements.outputs(items))


def release_line(items, members):
    return frozenset(k for k in members if items[k].get("after"))


def peers(items, key):
    """Completed outputs on this release line constrain one another."""
    if not items[key].get("output"):
        return
    current = release_line(items, upstream(items, [key]))
    for other in requirements.outputs(items):
        if other != key and items[other].get("state") == "pass":
            if release_line(items, upstream(items, [other])) == current:
                yield other


def shared_build(items, key):
    """Use the same version witness before and after reopening a prerequisite.

    Outputs on one line and their hard requirements must agree. A shared hard
    requirement also ties two lines, whereas a mere ordering edge never does.
    This is advice, not authority to publish or to change the user's target.
    """
    groups = {}
    for destination in requirements.outputs(items):
        members = upstream(items, [destination])
        groups.setdefault(release_line(items, members), set()).update(members)
    linked = {key}
    pending = list(groups.values())
    while pending:
        group = next((group for group in pending if not linked.isdisjoint(group)), None)
        if group is None:
            break
        pending.remove(group)
        linked.update(group)
    # An accepted deliverable takes precedence over unfinished preparation or
    # ancillary repairs. Keep the recorded request order to break ties.
    choices = [
        row
        for k, row in items.items()
        if k != key and k in linked and row.get("state") == "pass" and row.get("build")
    ]
    if choices:
        reference = min(
            choices, key=lambda row: (row.get("origin") == "bug", not row.get("output"))
        )
        return reference["build"]
    return None


def delivery_conflict(items, key, build):
    return next((k for k in peers(items, key) if items[k].get("build") != build), None)


@dataclass(frozen=True)
class Target:
    """Facts about the current deliverable, independent of any receipt owed."""

    required: bool
    sources: tuple

    @classmethod
    def for_item(cls, items, key):
        parents = upstream(items, items[key].get("needs", []))
        sources = sorted(parents | set(peers(items, key)))
        return cls(
            key in versioned(items),
            tuple(
                (k, items[k]["build"])
                for k in sources
                if items[k].get("state") == "pass" and items[k].get("build")
            ),
        )

    def conflict(self, build):
        return next((k for k, other in self.sources if other != build), None)

    def prior(self, row):
        build = row.get("verify_only")
        return policy.prior(
            due="verify_only" in row,
            required=self.required,
            versioned=bool(build),
            conflict=bool(self.conflict(build)),
        )

    def check(self, build):
        require(not self.required or build, "交付物和对应的验收项需用 build 标明实际版本")
        other = self.conflict(build)
        require(not other, f"与 {other} 的验收版本不符。请核实目标版本，独立发布线用 after")


def check_delivery_build(items, key, build):
    other = delivery_conflict(items, key, build)
    require(not other, f"交付物须与 {other} 同版。核实目标版本，独立发布线用 after 或分开登记")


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


def destinations(row):
    return {f[2] for f in row.get("files", ()) if len(f) == 3}


def record_files(items, key, files):
    """Remember the first independently observed destinations, excluding shared attachments."""
    row = items[key]
    row["files"] = files
    locations = destinations(row)
    if not locations:
        return
    for other, peer in items.items():
        if key == other or peer.get("state") != "pass":
            continue
        previous = destinations(peer)
        if locations - previous and previous - locations:
            # One record per pair, independent of which item was reopened first.
            if key not in peer.get("separate_from", {}):
                row.setdefault("separate_from", {}).setdefault(
                    other, [sorted(locations), sorted(previous)]
                )


def check_merged_files(items, audit):
    """An earlier pair of distinct destinations must not silently become a single copy."""
    first = {}
    for entry in audit:
        first.setdefault(entry["id"], entry)
    for key, entry in first.items():
        if entry["status"] != "pass":
            continue
        current = destinations(items[key])
        for other, (left, right) in items[key].get("separate_from", {}).items():
            peer = first.get(other)
            if not peer or peer["status"] != "pass" or not current:
                continue
            previous = destinations(items[other])
            shared = current & previous
            if not shared:
                continue
            # An added common attachment is fine. A formerly separate copy now
            # supplied by a single location needs confirmation, even with extras.
            lost_copy = current <= previous or previous <= current
            new_shared = shared - (set(left) & set(right))
            replaced_copy = bool(new_shared) and not (
                set(left) <= current and set(right) <= previous
            )
            if lost_copy or replaced_copy:
                require(
                    any(
                        e.get("shared", "").strip() and e["shared"] != e["seen"]
                        for e in (entry, peer)
                    ),
                    f"{key} 和 {other} 原本分别交付，复验后有文件合并到同一处。请核对两处文件，"
                    "确实改为共用时在其中一项首条 audit 用 shared 说明依据",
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
