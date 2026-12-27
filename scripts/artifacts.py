"""Match deliveries to hard prerequisites and to each observed destination."""

import hashlib
import os
from collections import Counter, defaultdict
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
    return row.get("output") == "file" or bool(
        row.get("expected_files") or row.get("file_required")
    )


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


def release_line(items, key):
    """Version groups are independent of order. Preserve old declared boundaries on upgrade."""
    if "line" in items[key]:
        return items[key]["line"]
    return frozenset(k for k in upstream(items, [key]) if items[k].get("_legacy_line"))


def peers(items, key):
    """Completed outputs on this release line constrain one another."""
    if not items[key].get("output"):
        return
    current = release_line(items, key)
    for other in requirements.outputs(items):
        if other != key and items[other].get("state") == "pass":
            if release_line(items, other) == current:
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
        groups.setdefault(release_line(items, destination), set()).update(members)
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
        require(not other, f"与 {other} 的验收版本不符。请核实目标版本，独立发布线用 line")


def check_delivery_build(items, key, build):
    other = delivery_conflict(items, key, build)
    require(not other, f"交付物须与 {other} 同版。核实目标版本，独立发布线用 line 或分开登记")


def check_files(items, row, files, derived=None, *, legacy=False):
    earlier = [
        f for key in upstream(items, row.get("needs", [])) for f in items[key].get("files", [])
    ]
    match_inputs(earlier, files, derived, legacy=legacy)


def match_inputs(earlier, files, derived=None, *, legacy=False):
    """Compare evidence with inputs from the specific operation under review."""
    # An input constrains which contents can be copied, never how many copies
    # of each the user ordered. Promise.check_files owns declared multiplicity.
    variants = defaultdict(set)
    for name, digest, *_ in earlier:
        variants[name.casefold()].add(digest)
    for name, digest, *_ in files:
        sources = variants.get(name.casefold())
        require(
            not sources or digest in sources,
            f"{name} 与前置验收的同名文件内容不同，请核实用户下载的实际文件",
        )
    for name, digest, *location in files:
        # Old receipts did not distinguish derived outputs (e.g. CSV -> ZIP).
        # Never exempt a same-name mismatch, even when reopening an earlier job.
        if location and earlier and not any(f[1] == digest for f in earlier):
            require(derived, f"{name} 与前置文件内容不同。若为另行生成的产物，用 derived 说明转换")
            require(
                isinstance(derived, str) and any(c.isalnum() for c in derived),
                "请说明从前置文件到新产物的转换",
            )


def delivery_pairs(outcomes):
    """Keep both sides' last observations, including when either result was reopened."""
    last = {}
    for outcome in outcomes:
        if not outcome.required:
            continue
        key = outcome.attempt.key
        for other, other_files in last.items():
            if other == key:
                continue
            left, right = outcome.required, other_files
            left_places, right_places = places(left), places(right)
            if left_places - right_places and right_places - left_places:
                yield key, left, other, right
        last[key] = outcome.required


def places(files):
    return {f[2] for f in files if len(f) == 3}


def still_separate(old, now, common):
    """Establish independent copies by retained destinations, names or content.

    If everything moved and changed, no number of extra attachments establishes
    what the shared file replaced. The reviewer must explain the correspondence.
    """
    previous = places(old)
    current = places(now)
    lost = [f for f in old if len(f) == 3 and f[2] not in current]
    if not lost:
        return True
    candidates = [f for f in now if len(f) == 3 and f[2] not in common | previous]
    if len(candidates) < len(lost):
        return False
    # A named output cannot be replaced by an identically sized or even
    # byte-identical attachment while that name is still in use elsewhere.
    retained = {f[0] for f in now}
    names = Counter(f[0] for f in lost if f[0] in retained)
    renamed = Counter(f[1] for f in lost if f[0] not in retained)
    for name, digest, _ in candidates:
        if names[name]:
            names[name] -= 1
        elif renamed[digest]:
            renamed[digest] -= 1
    return not (+names or +renamed)


def unmatched_destinations(slots):
    """Assign a distinct location to each promised file, independent of input order.

    Follow an alternating path to reassign an earlier flexible claim before
    declaring a shortage. Return the conflicting group, not a random file.
    """
    occupant, held = {}, {}
    for claim in slots:
        queue, via = [claim], {}
        for current in queue:
            for location in slots[current]:
                if location in via:
                    continue
                via[location] = current
                if location in occupant:
                    queue.append(occupant[location])
                    continue
                while location is not None:
                    target = via[location]
                    occupant[location] = target
                    location, held[target] = held.get(target), location
                break
            else:
                continue
            break
        else:
            return {key for key, _ in queue}
    return set()


def check_destinations(items, first, current):
    """Allocate declared delivery slots. Reading a source never grants permission to share."""
    outputs = {
        k for k in current if items[k].get("origin") != "bug" and items[k].get("expected_files")
    }
    slots = {}
    for key in sorted(outputs):
        entry = first[key]
        if entry.get("shared", "").strip() and entry["shared"] != entry["seen"]:
            continue
        files = current[key]
        if any(len(f) != 3 for f in files):
            continue  # An old manifest never established physical locations.
        expected = items[key]["expected_files"]
        names = [None] * expected if isinstance(expected, int) else expected
        for index, name in enumerate(names):
            slots[key, index] = tuple(loc for file, _, loc in files if name is None or name == file)
    conflict = unmatched_destinations(slots)
    require(
        not conflict,
        f"{'、'.join(sorted(conflict))} 的文件位置不足以分别交付。请逐份核对，确实获准共用时在相应首条 audit 用 shared 说明依据",
    )


def check_merged_files(items, audit, outcomes):
    """Assess ownership across the entire delivery before examining old obligations."""
    first = {}
    for entry in audit:
        first.setdefault(entry["id"], entry)
    current = {
        k: items[k].get("files", ())
        for k, entry in first.items()
        if entry["status"] == "pass" and items[k].get("files")
    }
    locations = {key: places(files) for key, files in current.items()}
    uses = Counter(place for group in locations.values() for place in group)
    shared = {place for place, count in uses.items() if count > 1}
    if not shared:
        return
    check_destinations(items, first, current)
    # Keep a retained original, even when other items attach it. A moved
    # copy needs its own witness. When three recipients now show just two
    # files, neither shared file can make up the loss in the other comparison.
    for key, left, other, right in delivery_pairs(outcomes):
        if (
            key not in current
            or other not in current
            or locations[key].isdisjoint(locations[other])
        ):
            continue
        if not (
            still_separate(left, current[key], shared)
            and still_separate(right, current[other], shared)
        ):
            entries = first[key], first[other]
            require(
                any(e.get("shared", "").strip() and e["shared"] != e["seen"] for e in entries),
                f"{key} 和 {other} 原本分别交付，无法确认共用后两处仍然齐全。请核对两处文件，"
                "在其中一项首条 audit 用 shared 说明逐份去向或获准共用的依据",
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
