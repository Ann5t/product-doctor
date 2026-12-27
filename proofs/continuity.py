"""Keep histories distinct until we have compared the actions they still authorize."""

from copy import deepcopy
from itertools import product

from proofs.contracts import finish
from proofs.histories import boolean, plan, result
from proofs.records import BITS, attempt


def allowed(p, state, event):
    snapshot = deepcopy(state)
    try:
        p.apply_checked(snapshot, p.requirements.capture(event, False))
    except p.Stop:
        if snapshot != state:
            raise ValueError(f"rejection changed the record for {event}")
        return False
    return True


def route(i, offline):
    return ("west" if i else "east", "lost" if offline else "direct")


def retry_histories(p):
    """All prefixes with two named methods, before or after a receipt interruption.

    No quotient by visible state. Replay through the installed reducer, then probe
    the next operations on independent copies. Lean counts the original requests.
    """
    routes = list(product(BITS, repeat=2))
    for length in range(5):
        for path in product(routes, repeat=length):
            if any(sum(i == side for i, _ in path) > 2 for side in BITS):
                continue
            events = [plan("send", send=dict(output="result"))]
            for side, offline in path:
                method, _ = route(side, offline)
                events.append(attempt("send", method=method))
                if offline:
                    events.extend(
                        [
                            result("send", "block", resume="look up receipt"),
                            result("send", "reopen"),
                        ]
                    )
                events.append(result("send", "progress", effect="absent"))
            states = []
            for suffix in (
                [],
                [result("send", "block", resume="online"), result("send", "reopen")],
                [
                    result("send", "withdraw", request="cancel"),
                    dict(op="pause", evidence="hold"),
                    dict(op="resume", evidence="resume"),
                    result("send", "reopen", request="restore"),
                ],
            ):
                state = None
                for n, event in enumerate(events + suffix):
                    entry = p.requirements.capture(event, n == 0)
                    state = p.history_rules.replay(
                        state, dict(entry, schema=p.history_rules.SCHEMA)
                    )
                p.history_rules.current(state)
                p.summary("probe", n + 1, state)
                states.append(state)
            flags = []
            for state in states:
                for method in ("east", "west", "third"):
                    flags.append(allowed(p, state, attempt("send", method=method)))
                flags.append(allowed(p, state, attempt("send", "r3", "east")))
            steps = ", ".join(f".{a}{b}" for a, b in (route(*item) for item in path))
            yield f"Continuity.frontier [{steps}] [{', '.join(map(boolean, flags))}]"


def manifest_histories(task, p, root):
    """An item's obligations stay in force across rechecks and scope-preserving changes."""
    for i, (remote, change, outage, extra, new_build) in enumerate(product(BITS, repeat=5)):
        folder = root / f"parts{i}"
        folder.mkdir()
        a, b, c, d = [folder / name for name in ("one", "two", "moved", "other")]
        for f, data in zip((a, b, c, d), (b"one", b"two", b"one", b"extra")):
            f.write_bytes(data)
        initial = plan("backup", backup=dict(output="result" if remote else "file"))
        job = task(p, folder, "parts", initial)
        job.send(attempt("backup"))
        job.send(result("backup"), paths=[a, b])
        text = "backup"
        if change:
            job.send(
                result("backup", "withdraw", request="stop"),
                result("backup", "reopen", request="restore"),
            )
            text += "\nstop\nrestore"
        else:
            job.send(result("backup", "reopen"))
        if outage:
            job.send(result("backup", "block", resume="mount"), result("backup", "reopen"))
        version = "r3" if new_build else "r2"
        readback = dict(verify=True) if remote and not new_build else {}
        job.send(attempt("backup", version, "distinct check", **readback))
        receipt = result("backup", evidence="rechecked")
        short = job.accepts(receipt, paths=[a])
        substituted = not short and not new_build and job.accepts(receipt, paths=[a, c])
        if short or substituted:
            yield remote, change, outage, extra, new_build, short, substituted, False, False
            continue
        complete = [c, d if new_build else b] + ([a] if extra else [])
        moved = job.accepts(receipt, paths=complete)
        audit = [
            dict(
                id="backup",
                part=n,
                seen=f"checked stage {n}",
                shared="one set",
                build=version,
                status="pass",
            )
            for n in range(1, 4 if change else 2)
        ]
        closed = (
            moved
            and job.send(dict(op="finish", request=text, audit=audit), paths=complete)["complete"]
        )
        yield remote, change, outage, extra, new_build, short, substituted, moved, closed


def occurrences(task, p, root):
    """Same words at different positions, different owners, and one shared verb."""
    for i, (full, reverse, late, enumeration) in enumerate(product(BITS, repeat=4)):
        join = "、" if enumeration else "，"
        raw = f"生成 PNG{join}SVG。保留源稿。"
        change = f"取消 PNG{join}SVG。"
        initial = dict(plan("png", "svg", "source"), request=raw)
        if late:
            initial["items"]["png"] = dict(output="result")
        job = task(p, root, f"clause{i}", initial)
        if late:
            job.send(attempt("png"))
        source = raw + change if full else change

        def cancel(key, part, words=source):
            return result(key, "withdraw", request=words, part=part)

        stale = job.accepts(cancel("svg", 2))
        detached = job.accepts(cancel("svg", 5, raw + "取消 PNG。SVG。"))
        borrowed = job.accepts(cancel("source", 5))
        todo = [("png", 4), ("svg", 5)]
        if reverse:
            todo.reverse()
        first, other = todo
        job.send(dict(cancel(*first), also={other[0]: other[1]}))
        if late:
            job.send(result("png", "progress", effect="absent"))
        view = p.ledger(root, job.name)
        mapped = view["bindings"] == dict(png=[1, 4], svg=[2, 5], source=[3])
        job.send(attempt("source"), result("source"))
        closed = finish(
            job,
            raw + change,
            ("png", None),
            ("svg", None),
            ("source", "r2"),
            ("png", None),
            ("svg", None),
        )
        yield full, reverse, late, enumeration, stale, detached, borrowed, mapped, closed


def intake(task, p, root):
    """Before a first observation the independent promise is the only source of truth."""
    for i, (named, same_name, remote, introduced) in enumerate(product(BITS, repeat=4)):
        folder = root / f"intake{i}"
        folder.mkdir()
        first, other = folder / "one", folder / "other"
        second = folder / "copy" / ("one" if same_name else "two")
        second.parent.mkdir()
        for f in (first, second, other):
            f.write_bytes(b"same bytes")
        promise = dict(
            output="result" if remote else "file",
            expected_files=[first.name, second.name] if named else 2,
        )
        if introduced:
            job = task(p, folder, "intake", plan("prepare"))
            job.send(
                dict(
                    op="add",
                    origin="request",
                    request="copies",
                    source="new request",
                    item=dict(accept="copies", **promise),
                    id="copies",
                )
            )
            job.send(attempt("prepare"), result("prepare"))
        else:
            job = task(p, folder, "intake", plan("copies", copies=promise))
        hinted = job.view.get("expected_files") == promise["expected_files"]
        job.send(attempt("copies"))

        short = job.accepts(result("copies"), paths=[first])
        replacement = not short and job.accepts(result("copies"), paths=[first, other])
        pair = [first, other if replacement else second]
        ready = replacement or job.accepts(result("copies"), paths=pair)
        targets = [("prepare", "r2")] if introduced else []
        targets.append(("copies", "r2"))
        text = "\n".join(k for k, _ in targets)
        closed = ready and finish(job, text, *targets, paths=pair)
        yield named, same_name, remote, introduced, hinted, short, replacement, closed


def correspondence(task, p, root):
    """Different directory, order or build. Preserve the association, not just totals."""
    for i, (moved, swapped, new, aliases, named) in enumerate(product(BITS, repeat=5)):
        base = root / f"pair{i}"
        names = ["report.csv", "report.csv" if aliases else "details.csv"]
        files = []
        for n, name in enumerate(names):
            file = base / f"source{n}" / name
            file.parent.mkdir(parents=True)
            file.write_bytes(bytes([n]))
            files.append(file)
        expected = names if named else 2
        job = task(
            p, base, "assoc", plan("docs", docs=dict(output="file", expected_files=expected))
        )
        job.send(attempt("docs"))
        job.send(result("docs"), paths=files)
        build = "r3" if new else "r2"
        job.send(result("docs", "reopen"), attempt("docs", build))
        if moved:
            files = [base / f"moved{n}" / name for n, name in enumerate(names)]
        for n, file in enumerate(files):
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(bytes([1 - n if swapped else n]))
        accepted = job.accepts(result("docs"), paths=files[::-1])
        if not accepted:
            for n, file in enumerate(files):
                file.write_bytes(bytes([n]))
            job.send(result("docs"), paths=files)
        closed = finish(job, "docs", ("docs", build), paths=files)
        yield moved, swapped, new, aliases, named, accepted, closed


def messages(task, p, root):
    """The new occurrence and the same word with an older owner get different answers."""
    for i, (repeated, later, read, reverse) in enumerate(product(BITS, repeat=4)):
        text = "导出甲、乙。留丙。留丁。"
        job = task(p, root, f"message{i}", dict(plan("a", "b", "c", "d"), request=text))
        owners = ["a", "b", "c", "d"]
        if repeated:
            for op, more in (("withdraw", "取消甲。"), ("reopen", "恢复甲。")):
                text += more
                owners.append("a")
                job.send(result("a", op, request=text, part=len(owners)))
        text += "取消甲、乙。"
        a = len(owners) + 1
        owners += ["a", "b"]
        todo = [("a", a), ("b", a + 1)]
        first, second = todo[::-1] if reverse else todo
        job.send(
            result(first[0], "withdraw", request=text, part=first[1], also={second[0]: second[1]})
        )
        if read:
            job.send(attempt("c", mode="read", instead="independent"), result("c"))
        if later:
            text += "撤回丁。"
            owners.append("d")
            job.send(result("d", "withdraw", request=text, part=len(owners)))
        saved = p.ledger(root, job.name)
        useful = {"a", "b"} <= set(saved["withdrawn"]) and not saved.get("unbound_parts")
        stale = job.accepts(result(second[0], "withdraw", request=text, part=2))
        changed = saved["bindings"][second[0]][-1] == second[1] and not job.accepts(
            result(second[0], "withdraw", request=text, part=second[1])
        )
        if not changed:
            yield repeated, later, read, reverse, useful, stale, changed, False
            continue
        live = ["c"] if later else ["c", "d"]
        for key in live:
            if key != "c" or not read:
                job.send(attempt(key), result(key))
        closed = finish(job, text, *[(k, "r2" if k in live else None) for k in owners])
        yield repeated, later, read, reverse, useful, stale, changed, closed


def witnesses(task, p, root):
    """A shared supporting document must not acquire an extra owner at a version boundary."""
    for i, (named, upgrade, remote, extra) in enumerate(product(BITS, repeat=4)):
        base = root / f"witness{i}"
        base.mkdir()
        notes, guide, copy = [base / name for name in ("notes", "guide", "copy")]
        for f in (notes, guide, copy):
            f.write_bytes(f.name.encode())
        declared = ["guide"] if named else 1
        job = task(
            p,
            base,
            "owned",
            plan(
                "notes",
                "guide",
                notes=dict(output="file", expected_files=["notes"]),
                guide=dict(output="result" if remote else "file", expected_files=declared),
            ),
        )
        old = "r2"
        new = "r3" if upgrade else old
        for key, file in (("notes", notes), ("guide", guide)):
            job.send(attempt(key, old, mode="read"))
            job.send(result(key), paths=[file])
        if upgrade:
            job.send(
                result("notes", "reopen"),
                result("guide", "reopen"),
                attempt("notes", new, mode="read"),
            )
            job.send(result("notes"), paths=[notes])
        else:
            job.send(result("guide", "reopen"))
        job.send(
            attempt(
                "guide",
                new,
                "recheck",
                **(dict(verify=True) if remote and not upgrade else dict(mode="read")),
            )
        )
        job.send(result("guide"), paths=[guide, notes] if not extra else [guide, copy])
        job.send(
            result("guide", "reopen"),
            attempt(
                "guide", new, "another", **(dict(verify=True) if remote else dict(mode="read"))
            ),
        )
        swapped = job.accepts(result("guide"), paths=[notes])
        ready = not swapped and job.accepts(result("guide"), paths=[guide])
        if not swapped and not ready:
            job.send(result("guide"), paths=[guide, copy if extra else notes])
        closed = (
            finish(
                job,
                "notes\nguide",
                ("notes", new),
                ("guide", new),
                paths=[notes, guide] + ([copy] if extra and not ready else []),
            )
            if not swapped
            else False
        )
        yield named, upgrade, remote, extra, swapped, ready, closed


def propagation(task, p, root):
    """Separate copies in a dependency chain need independent content witnesses."""
    for i, (identical, indirect, remote, mixed) in enumerate(product(BITS, repeat=4)):
        base = root / f"flow{i}"
        files = []
        for n in range(4):
            f = base / str(n) / "price.csv"
            f.parent.mkdir(parents=True)
            f.write_bytes(bytes([0 if identical else n % 2]))
            files.append(f)
        promise = dict(output="file", expected_files=["price.csv"] * 2)
        if not identical:
            promise["expected_variants"] = {"price.csv": 2}
        keys = ["make"] + (["approve"] if indirect else []) + ["send"]
        initial = plan(
            *keys,
            make=promise,
            send=dict(promise, output="result" if remote else "file", needs=[keys[-2]]),
        )
        if indirect:
            initial["items"]["approve"] = dict(needs=["make"])
        job = task(p, base, "forward", initial)
        job.send(attempt("make"))
        job.send(result("make"), paths=files[:2])
        if indirect:
            job.send(attempt("approve"), result("approve"))
        job.send(attempt("send", mode="read"))
        short = job.accepts(result("send"), paths=files[2:3])
        files[3].write_bytes(b"\x00" if mixed and not identical else b"bad")
        wrong = not short and job.accepts(result("send"), paths=files[2:])
        files[3].write_bytes(files[1].read_bytes())
        matched = not (short or wrong) and job.accepts(result("send"), paths=files[2:][::-1])
        closed = matched and finish(job, "\n".join(keys), *[(k, "r2") for k in keys], paths=files)
        yield identical, indirect, remote, mixed, short, wrong, matched, closed


def paired_deliveries(task, p, root):
    """Opening one side before observing the other must not erase a destination."""
    for i, (early, reverse, extra, same, moved) in enumerate(product(BITS, repeat=5)):
        base = root / f"sides{i}"
        keys = ("right", "left") if reverse else ("left", "right")
        a, b = keys
        first, last, other, note = (
            base / dest / ("note" if dest == "extra" else "guide")
            for dest in ("east", "west", "new", "extra")
        )
        for f in (first, last, other, note):
            f.parent.mkdir(parents=True)
            f.write_bytes(b"same")
        pin = dict(output="file", expected_files=["guide"])
        job = task(p, base, "sides", plan(*keys, left=pin, right=pin))
        job.send(attempt(a))
        job.send(result(a), paths=[first])
        if early:
            job.send(result(a, "reopen"))
        job.send(attempt(b, **(dict(instead="independent check") if early else {})))
        job.send(result(b), paths=[last])
        if not early:
            job.send(result(a, "reopen"))
        job.send(attempt(a))
        where = last if same else other if moved else first
        files = [where] + ([note] if extra else [])
        job.send(result(a), paths=files)
        audit = [
            dict(part=n, id=k, status="pass", build="r2", seen="physical copy " + k)
            for n, k in enumerate(keys, 1)
        ]
        event = dict(op="finish", request="\n".join(keys), audit=audit)
        paths = list(dict.fromkeys(files + [last]))
        closed = job.accepts(event, paths=paths)
        if not closed:
            audit[0]["shared"] = "The recipients explicitly agreed to share this file"
        explained = closed or job.accepts(event, paths=paths)
        yield early, reverse, extra, same, moved, closed, explained


def chronology(task, p, root):
    """A clerk's entry order cannot confer permission against a later instruction."""
    for i, (remote, stopped, other, later) in enumerate(product(BITS, repeat=4)):
        raw = "letter\nnotes"
        first = plan("letter", "notes", letter=dict(output="result") if remote else {})
        job = task(p, root, f"order{i}", first)
        owners = ["letter", "notes"]
        text = raw
        if not stopped:
            text += "\ncancel"
            job.send(result("letter", "withdraw", request=text, part=3))
            owners.append("letter")
        text += "\nprevious\nfinal"
        first = len(owners) + 1
        last = first + 1
        owners += ["letter", "letter"]
        governing = "withdraw" if stopped else "reopen"
        stale = "reopen" if stopped else "withdraw"
        job.send(result("letter", governing, request=text, part=last))
        if other:
            text += "\nno notes"
            job.send(result("notes", "withdraw", request=text, part=last + 1))
            owners.append("notes")
        accepted = job.accepts(result("letter", stale, request=text, part=first))
        noted = not accepted and job.accepts(result("letter", "adopt", request=text, part=first))
        if not noted:
            yield remote, stopped, other, later, accepted, noted, False, False
            continue
        if later:
            text += "\nnew decision"
            owners.append("letter")
            job.send(result("letter", stale, request=text, part=len(owners)))
        action = job.accepts(attempt("letter"))
        if action:
            job.send(result("letter"))
        if not other:
            job.send(attempt("notes"), result("notes"))
        closed = finish(
            job,
            text,
            *[
                (key, "r2" if (action if key == "letter" else not other) else None)
                for key in owners
            ],
        )
        yield remote, stopped, other, later, accepted, noted, action, closed


def upgrade_decisions(_task, p, _root):
    """Pre-17 records have source digests but no punctuation. Upgrade at every boundary."""
    for offline, extra, later in product(BITS, repeat=3):
        raw = "导出甲。导出乙。保留预览。"
        prior = raw + "取消甲。取消乙。"
        rows = [
            dict(plan("a", "b", "c"), request=raw),
            result("a", "withdraw", request=prior, part=4),
        ]
        end = prior + "取消预览。"
        rows.append(result("c", "withdraw", request=end, part=6))
        state = None
        for n, event in enumerate(rows):
            current = n == 2 and extra
            entry = p.requirements.capture(event, n == 0)
            if not current:
                entry.pop("joins", None)
            state = p.history_rules.replay(
                state, dict(entry, schema=p.history_rules.SCHEMA if current else 16)
            )
        p.history_rules.current(state)
        if offline:
            p.apply_checked(state, dict(op="pause", evidence="hold"))
            p.apply_checked(state, dict(op="resume", evidence="resume"))
        repeated = allowed(p, state, result("a", "withdraw", request=end, part=4))
        correct = result("b", "withdraw", request=end, part=5)
        remaining = allowed(p, state, correct)
        p.apply_checked(state, p.requirements.capture(correct, False))
        state2 = None
        raw = "寄送。"
        end = raw + "继续寄送。取消寄送。"
        history = [
            dict(plan("post", post=dict(output="result")), request=raw),
            result("post", "withdraw", request=end, part=3),
            result("post", "reopen", request=end, part=2),
        ]
        if later:
            history.append(result("post", "withdraw", request=end + "再次确认取消。", part=4))
        for n, event in enumerate(history):
            state2 = p.history_rules.replay(
                state2, dict(p.requirements.capture(event, n == 0), schema=16)
            )
        p.history_rules.current(state2)
        stale = allowed(p, state2, attempt("post"))
        fresh = allowed(p, state2, result("post", "reopen", request="现在恢复寄送"))
        yield offline, extra, later, repeated, remaining, stale, fresh


def first_files(task, p, root):
    """A shared file's role comes from its location and the agreement, not the check number."""
    for i, (promised, duplicate, first, switch) in enumerate(product(BITS, repeat=4)):
        base = root / f"share{i}"
        base.mkdir()
        a, b = base / "intro", base / "index"
        c = base / "copy" / "intro"
        c.parent.mkdir()
        for f in (a, b, c):
            f.write_bytes(f.name.encode())
        spec = dict(output="file")
        own = dict(spec, expected_files=["intro", "index"]) if promised else spec
        job = task(p, base, "guides", plan("a", "b", a=spec, b=own))
        job.send(attempt("a"))
        job.send(result("a"), paths=[a])
        job.send(attempt("b"))
        shared = c if duplicate else a
        if not first:
            job.send(result("b"), paths=[b, shared] if promised else [b])
            job.send(result("b", "reopen"), attempt("b"))
        job.send(result("b"), paths=[b, shared])
        job.send(result("b", "reopen"))
        if switch:
            job.send(result("a", "reopen"), attempt("a", "r3"))
            job.send(result("a"), paths=[a])
        version = "r3" if switch else "r2"
        job.send(attempt("b", version))
        names = job.view["prior_files"]["r2"]
        ready = job.accepts(result("b"), paths=[b])
        if not ready:
            job.send(result("b"), paths=[shared, b])
        out = [a, b] + ([c] if duplicate and not ready else [])
        closed = finish(job, "a\nb", ("a", version), ("b", version), paths=out)
        yield promised, duplicate, first, switch, len(names) == 2, ready, closed


def boundaries(task, p, root):
    """Identical review hints are not identical source text."""
    phrases = [
        ("保存后安装", "保存并安装"),
        ("甲和乙", "甲与乙"),
        ("查，改", "查、改"),
        ("A  B", "A B"),
    ]
    for i, (word, pair, append, gap) in enumerate(product(BITS, repeat=4)):
        text, changed = phrases[int(word) * 2 + int(pair)]
        original = "按钮上写「" + text + "」。"
        raw = original
        size = len(p.requirements.parts(original))
        initial = dict(plan("button"), request=raw, bindings={"button": list(range(1, size + 1))})
        job = task(p, root, f"boundary{i}", initial)
        owners = ["button"] * size
        if append:
            addon = "保留说明。"
            job.send(
                dict(
                    op="add",
                    origin="request",
                    request=addon,
                    id="notes",
                    source="message",
                    item=dict(accept="notes"),
                )
            )
            raw += addon
            owners.append("notes")
        if gap:
            raw = "显示标题。" + raw
            job.send(
                dict(
                    op="add",
                    origin="gap",
                    request=raw,
                    part=1,
                    id="title",
                    source="initial",
                    item=dict(accept="title"),
                )
            )
            owners.insert(0, "title")
        for key in ["button"] + (["notes"] if append else []) + (["title"] if gap else []):
            job.send(attempt(key), result(key))
        audit = [
            dict(
                id=key, part=n, status="pass", build="r2", seen=f"review {n}", shared="same control"
            )
            for n, key in enumerate(owners, 1)
        ]
        modified = raw.replace(text, changed)
        hints = p.requirements.parts(raw) == p.requirements.parts(modified)
        accepted = job.accepts(dict(op="finish", request=modified, audit=audit))
        closed = not accepted and job.accepts(dict(op="finish", request=raw, audit=audit))
        yield word, pair, append, gap, hints, accepted, closed


def sources(task, p, root):
    """Re-reading the same message separately or in context must preserve its actual text."""
    for i, (full, stop, newline, context) in enumerate(product(BITS, repeat=4)):
        initial = "提交审批" + ("。" if stop else "")
        change = "同时发布公告。"
        raw = initial + ("\n" if newline else "" if stop else "。") + change
        bad = "提交审批后发布公告。"
        job = task(p, root, f"seam{i}", dict(plan("a"), request=initial))
        ok = job.accepts(
            dict(
                op="add",
                origin="request",
                id="b",
                item=dict(accept="notice"),
                source="amendment",
                request=raw if full else change,
            )
        )
        if not ok:
            yield full, stop, newline, context, ok, False, False
            continue
        if context:
            tail = "关闭提醒。"
            job.send(
                dict(
                    op="add",
                    origin="request",
                    id="c",
                    source="later",
                    request=tail,
                    item=dict(accept="off"),
                )
            )
            bad += tail
            raw += tail
        keys = ["a", "b"] + (["c"] if context else [])
        audit = []
        for n, k in enumerate(keys, 1):
            job.send(attempt(k), result(k))
            audit.append(dict(id=k, status="pass", part=n, seen="verified " + k, build="r2"))
        accepted = job.accepts(dict(op="finish", request=bad, audit=audit))
        closed = not accepted and job.accepts(dict(op="finish", request=raw, audit=audit))
        yield full, stop, newline, context, ok, accepted, closed


def distribution(task, p, root):
    """After moving and rebuilding, a larger set of notes is not evidence of separate ledgers."""
    for i, (renamed, changed, shared, extra) in enumerate(product(BITS, repeat=4)):
        base = root / f"destinations{i}"

        def make(folder, name, payload):
            f = base / folder / name
            f.parent.mkdir(exist_ok=True, parents=True)
            f.write_bytes(payload)
            return f

        old = {k: make(k, "ledger", b"old") for k in ("a", "b")}
        job = task(p, base, "both", plan("a", "b", a=dict(output="file"), b=dict(output="file")))
        for k, file in old.items():
            job.send(attempt(k))
            job.send(result(k), paths=[file])
        for k in old:
            job.send(result(k, "reopen"))
        paths = []
        for k in old:
            file = make(
                "common" if shared else k + "-new",
                "ledger2" if renamed else "ledger",
                b"new" if changed else b"old",
            )
            group = [file]
            if extra:
                group.append(make(k if shared else "common", "notice", b"notes"))
            job.send(attempt(k, "r3"))
            job.send(result(k), paths=group)
            paths += group
        audit = [
            dict(id=k, part=n, build="r3", seen="separate " + k, status="pass")
            for n, k in enumerate(old, 1)
        ]
        final = dict(op="finish", request="a\nb", audit=audit)
        paths = list(dict.fromkeys(paths))
        accepted = job.accepts(final, paths=paths)
        audit[0]["shared"] = "verified each ledger location and the identity of the shared file"
        after = accepted or job.accepts(final, paths=paths)
        yield renamed, changed, shared, extra, accepted, after


def gaps(task, p, root):
    """Insert a missing item without deleting the links between original occurrences."""
    for i, (early, delta, before, after) in enumerate(product(BITS, repeat=4)):
        left = "导出。"
        right = "同时安装。"
        initial = left if delta else "导出，随后安装。"
        job = task(
            p, root, f"additions{i}", dict(plan(*(["a"] if delta else ["a", "b"])), request=initial)
        )
        if delta:
            job.send(
                dict(
                    op="add",
                    origin="request",
                    source="message",
                    id="b",
                    item=dict(accept="install"),
                    request=right,
                )
            )
        if not early:
            for k in ("a", "b"):
                job.send(attempt(k), result(k))
        prefix = "看说明。" if before else ""
        suffix = "记录结果。" if after else ""
        good = prefix + ("导出。预览。同时安装。" if delta else "导出，预览，随后安装。") + suffix
        bad = prefix + ("导出。预览。后安装。" if delta else "导出，预览，同时安装。") + suffix
        event = dict(
            op="add",
            origin="gap",
            id="c",
            part=3 if before else 2,
            source="original",
            item=dict(accept="preview"),
            affects=[],
            reason="independent",
        )
        changed = job.accepts(dict(event, request=bad))
        kept = not changed and job.accepts(dict(event, request=good))
        if not kept:
            yield early, delta, before, after, changed, kept, False
            continue
        keys = (["pre"] if before else []) + ["a", "c", "b"] + (["post"] if after else [])
        for n, key in enumerate(keys, 1):
            if key in ("pre", "post"):
                job.send(dict(event, id=key, part=n, item=dict(accept=key)))
        while job.view.get("next"):
            key = job.view["next"]
            job.send(attempt(key), result(key))
        closed = finish(job, good, *[(k, "r2") for k in keys])
        yield early, delta, before, after, changed, kept, closed


def routes(task, p, root):
    """Urgency crosses a live chain without turning recommendations into obligations."""
    for i, (withdraw, indirect, ordered, appointed) in enumerate(product(BITS, repeat=4)):
        a = dict(kind="must" if appointed else "risk")
        a["after" if ordered else "needs"] = ["bridge"]
        initial = plan(
            "a",
            "b",
            "bridge",
            "c",
            "f",
            "d",
            a=a,
            b=dict(kind="risk"),
            bridge=dict(needs=["c", "f"]),
        )
        job = task(p, root, f"routes{i}", initial)
        if appointed:
            job.send(result("a", "first"))
        inherited = job.view["next"] == "c"
        stopped = "f" if indirect else "a"
        if withdraw:
            job.send(result(stopped, "withdraw", request="cancel task"))
        else:
            job.send(result(stopped, "block", resume="device online"))
        other = "c" if indirect else "d"
        picked = job.view["next"] == "b" and other in job.view["available"]
        jumped = job.accepts(attempt(other))
        if jumped:
            job.send(result(other, "progress", evidence="new independent observation"))
        job.send(result(stopped, "reopen", **(dict(request="restore task") if withdraw else {})))
        if appointed and withdraw and not indirect:
            job.send(result("a", "first"))
        resumed = job.view["next"] == "c" and job.accepts(attempt("c"))
        yield withdraw, indirect, ordered, appointed, inherited, picked, jumped, resumed


def new_orders(task, p, root):
    """A new occurrence of a whole accepted request is distinct from a redelivery."""
    for i, (later, group, closed, output) in enumerate(product(BITS, repeat=4)):
        words = "再打一份。" + ("加封面。" if group else "")
        raw = "打印样稿。" if later else words
        parts = 2 if group else 1
        item = dict(accept="additional copy")
        if output:
            item["output"] = "result"
        job = task(
            p,
            root,
            f"neworders{i}",
            dict(
                plan("a", a=dict(output="result") if output else {}),
                request=raw,
                bindings={"a": [1] if later else list(range(1, parts + 1))},
            ),
        )
        add = dict(
            op="add",
            origin="request",
            source="another copy",
            item=item,
            affects=[],
            reason="separate order",
        )
        done = [("a", "r2")] * (1 if later else parts)
        if later:
            job.send(attempt("a"), result("a"))
            raw += words
            job.send(dict(add, id="b", request=raw, part=list(range(2, 2 + parts))))
            done += [("b", "r2")] * parts
        fresh = list(range(len(done) + 1, len(done) + 1 + parts))
        event = dict(add, id="c", request=raw + words, part=fresh)
        early = job.accepts(event)
        if early:
            yield later, group, closed, output, early, False, False, False
            continue
        prev = "b" if later else "a"
        job.send(attempt(prev), result(prev))
        if closed:
            finish(job, raw, *done)
        stale = any(
            job.accepts(x)
            for x in (
                dict(event, request=words),
                dict(event, part=len(done)),
                {k: v for k, v in event.items() if k != "part"},
            )
        )
        if group and not stale:
            stale = job.accepts(dict(event, request=raw + "加封面。", part=fresh[0]))
        kept = not stale and job.accepts(event)
        passed = False
        if kept:
            job.send(attempt("c"), result("c"))
            passed = finish(job, raw + words, *done, *([("c", "r2")] * parts))
        yield later, group, closed, output, early, stale, kept, passed


def annotations(task, p, root):
    """Filing an earlier clause never consumes the context of another message."""
    for i, (split, reverse, other, paused) in enumerate(product(BITS, repeat=4)):
        raw = "制作简报。保留样张。"
        job = task(p, root, f"annotate{i}", dict(plan("make", "keep"), request=raw))
        if split:
            raw += "再做简报。撤掉简报。"
            job.send(result("make", "withdraw", request=raw, part=4))
            raw += "还是保留样张。撤掉样张。"
        else:
            raw += "再做简报。还是保留样张。撤掉简报。撤掉样张。"
            job.send(result("make", "withdraw", request=raw, part=5))
        job.send(result("keep", "withdraw", request=raw, part=6))
        old = [("make", 3), ("keep", 5 if split else 4)]
        audit = [
            ("make", None),
            ("keep", None),
            ("make", None),
            ("make" if split else "keep", None),
            ("keep" if split else "make", None),
            ("keep", None),
        ]
        if reverse:
            old.reverse()

        def prior(owner, n):
            return dict(op="adopt", id=owner, part=n, request=raw, evidence="superseded")

        job.send(prior(*old[0]))
        duplicate = job.accepts(prior(*old[0]))
        if paused:
            job.send(dict(op="pause", evidence="hold"), dict(op="resume", evidence="go"))
        if other:
            raw += "发布说明。"
            job.send(
                dict(
                    op="add",
                    id="notes",
                    origin="request",
                    part=7,
                    item=dict(accept="notes"),
                    source="new",
                    request=raw,
                )
            )
            audit.append(("notes", "r2"))
        accepted = job.accepts(prior(*old[1]))
        preserved = accepted and set(job.view.get("withdrawn", ())) == {"make", "keep"}
        if preserved and other:
            job.send(attempt("notes"), result("notes"))
        closed = preserved and finish(job, raw, *audit)
        yield split, reverse, other, paused, duplicate, accepted, preserved, closed


def derivative(task, p, root):
    """A repair may share evidence with an order. It cannot authorize another order."""
    for i, (bug, group, closed, output, revoked) in enumerate(product(BITS, repeat=5)):
        ops = dict(output="result") if output else {}
        raw = "给甲发通知。" + ("只在工作日发。" if group else "")
        count = 2 if group else 1
        job = task(
            p,
            root,
            f"derivative{i}",
            dict(plan("send", send=ops), request=raw, bindings={"send": list(range(1, count + 1))}),
        )
        if bug:
            job.send(
                dict(
                    op="add",
                    id="fix",
                    origin="bug",
                    source="周末排程有误",
                    parent="send",
                    item=dict(accept="修复排程"),
                ),
                attempt("fix"),
                result("fix"),
            )
        job.send(attempt("send"), result("send"))

        def finish_order(record, extra):
            observed = []
            for n, k in (
                [(i, "send") for i in range(1, count + 1)] + ([(1, "fix")] if bug else []) + extra
            ):
                observed.append(
                    dict(
                        part=n,
                        id=k,
                        seen=f"confirmed {n} {k}",
                        build="r2",
                        status="pass",
                        shared="related check",
                    )
                )
            return job.send(dict(op="finish", request=record, audit=observed))["complete"]

        if closed:
            finish_order(raw, [])
        action = dict(
            op="add",
            id="again",
            origin="request",
            source="new request",
            affects=[],
            reason="independent order",
            item=dict(accept="第二份通知", **ops),
        )
        if revoked:
            raw += "不再给甲发通知。"
            count += 1
            job.send(result("send", "withdraw", request=raw, part=count))
        wrong = (group or revoked) and job.accepts(
            dict(action, part=count + 1, request=raw + "给甲发通知。")
        )
        if revoked:
            observed = [
                dict(
                    part=n,
                    id=k,
                    seen=f"cancelled {n} {k}",
                    status="withdraw",
                    shared="same decision",
                )
                for n, k in (
                    [(j, "send") for j in range(1, count + 1)] + ([(1, "fix")] if bug else [])
                )
            ]
            verified = (
                not wrong and job.send(dict(op="finish", request=raw, audit=observed))["complete"]
            )
            yield bug, group, closed, output, revoked, wrong, False, verified
            continue
        positions = list(range(count + 1, count * 2 + 1))
        accepted = not wrong and job.accepts(dict(action, part=positions, request=raw + raw))
        verified = False
        if accepted:
            job.send(attempt("again"), result("again"))
            verified = finish_order(raw + raw, [(n, "again") for n in positions])
        yield bug, group, closed, output, revoked, wrong, accepted, verified


def targets(task, p, root):
    """Source occurrence plus distinct result, independent of working identifier."""
    for i, (complete, extra, initial, implicit) in enumerate(product(BITS, repeat=4)):
        raw = "给甲发回执。"
        distinct = "给乙发回执" if extra else "给甲发回执"
        prior = "给甲发回执"
        output = dict(output="result")
        start = dict(plan("a", a=output), request=raw, brief=dict(a=prior))
        if initial:
            start.update(brief=dict(a=prior, b=distinct), items=dict(a=output, b=output))
            if not implicit:
                start.update(bindings=dict(a=[1], b=[1]))
        try:
            job = task(p, root, f"targets{i}", start)
        except p.Stop:
            yield complete, extra, initial, implicit, False, False
            continue
        if complete:
            job.send(attempt("a"), result("a"))
            if not initial:
                finish(job, raw, ("a", "r2"))
        if not initial:
            add = dict(
                op="add",
                id="b",
                item=dict(accept=distinct, output="result"),
                origin="gap",
                source="order",
                affects=[],
                reason="separate",
            )
            if not implicit:
                add.update(part=1, request=raw)
            if not job.accepts(add):
                yield complete, extra, initial, implicit, False, False
                continue
        if not complete:
            job.send(attempt("a"), result("a"))
        started = job.accepts(attempt("b"))
        closed = False
        if started:
            job.send(result("b"))
            checks = [
                dict(id=k, part=1, status="pass", build="r2", seen=k + " observed") for k in "ab"
            ]
            closed = job.send(dict(op="finish", request=raw, audit=checks))["complete"]
        yield complete, extra, initial, implicit, started, closed


def concurrent_orders(task, p, root):
    """Non-work events do not erase the unprocessed scope of a joint change."""
    for i, (mid, started, reverse) in enumerate(
        product(("first", "block", "add", "pause"), BITS, BITS)
    ):
        initial = plan("a", "b", "c", "other", a=dict(output="result"), b=dict(output="result"))
        raw = initial["request"] + "\ncancel both"
        one, two = ("b", "a") if reverse else ("a", "b")
        job = task(p, root, f"share{i}", initial)
        job.send(result(one, "withdraw", request=raw, part=5))
        if mid == "add":
            raw += "\nindependent record"
            job.send(
                dict(
                    op="add",
                    origin="request",
                    id="record",
                    part=6,
                    request=raw,
                    source="new",
                    item=dict(accept="record"),
                    affects=[],
                    reason="separate",
                )
            )
        elif mid == "pause":
            job.send(dict(op="pause", evidence="hold"), dict(op="resume", evidence="back"))
        elif mid == "block":
            job.send(result("c", "block", resume="online"))
        else:
            job.send(result("c", "first"))
        if started:
            k = job.view["next"]
            job.send(attempt(k), result(k))
        accepted = job.accepts(result(two, "withdraw", request=raw, part=5))
        stopped = two in job.view.get("withdrawn", ())
        yield mid == "first", mid == "block", mid == "add", started, reverse, accepted, stopped


def variant_sets(task, p, root):
    """Only a declared variety of contents obliges recipients to receive both."""
    for i, (redundant, split, reverse, distinct, bilingual) in enumerate(product(BITS, repeat=5)):
        base = root / f"variants{i}"
        base.mkdir()

        def manual(folder, content):
            f = base / folder / "manual.pdf"
            f.parent.mkdir()
            f.write_bytes(content)
            return f

        zh = [manual("zh", b"zh")]
        if redundant:
            zh.append(manual("backup", b"zh"))
        en = [manual("en", b"en")]
        upstream = ["zh", "en"] if split else ["both"]
        states = {k: dict(output="file") for k in upstream}
        job = task(
            p,
            base,
            "drop",
            plan(
                *upstream,
                "ship",
                **states,
                ship=dict(
                    output="file", expected_files=["manual.pdf", "manual.pdf"], needs=upstream,
                    **({"expected_variants": {"manual.pdf": 2}} if distinct else {}),
                ),
            ),
        )
        for key, group in zip(upstream, [zh, en] if split else [zh + en]):
            job.send(attempt(key))
            job.send(result(key), paths=group)
        job.send(attempt("ship"))
        left = manual("left", b"zh")
        right = manual("right", b"en" if bilingual else b"zh")
        pair = [right, left] if reverse else [left, right]
        accepted = job.accepts(result("ship"), paths=pair)
        if not accepted:
            right.write_bytes(b"en")
            job.send(result("ship"), paths=pair)
        closed = finish(
            job,
            "\n".join(upstream + ["ship"]),
            *[(k, "r2") for k in upstream + ["ship"]],
            paths=zh + en + pair,
        )
        yield redundant, split, reverse, distinct, bilingual, accepted, closed


def renewed(task, p, root):
    """A new occurrence can carry the same decision for a different target."""
    for i, (restore, split, pause, remote) in enumerate(product(BITS, repeat=4)):
        raw = "发二月结算单。发三月结算单。" if not split else "发二月结算单。"
        labels = ["feb", "mar"] if not split else ["feb"]
        item = dict(output="result") if remote else {}
        job = task(
            p, root, f"renewed{i}", dict(plan(*labels, **{k: item for k in labels}), request=raw)
        )
        operation = "reopen" if restore else "withdraw"
        statement = "全部恢复。" if restore else "全部取消。"

        def change(k, op, words):
            nonlocal raw
            raw += words
            labels.append(k)
            job.send(result(k, op, request=raw, part=len(labels)))

        if restore:
            change("feb", "withdraw", "停发二月。")
        change("feb", operation, statement)
        previous = len(labels)
        if split:
            raw += "发三月结算单。"
            labels.append("mar")
            job.send(
                dict(
                    op="add",
                    origin="request",
                    source="new",
                    id="mar",
                    item=dict(accept="march", **item),
                    part=len(labels),
                    request=raw,
                    affects=[],
                    reason="separate",
                )
            )
        if restore:
            change("mar", "withdraw", "停发三月。")
        if pause:
            job.send(dict(op="pause", evidence="hold"), dict(op="resume", evidence="go"))
        raw += statement
        labels.append("mar")
        new = result("mar", operation, request=raw, part=len(labels))
        old = job.accepts(dict(new, part=previous))
        changed = not old and job.accepts(new)
        closed = False
        if changed:
            if not restore and job.accepts(attempt("mar")):
                yield restore, split, pause, remote, old, changed, False
                continue
            if restore:
                for key in ("feb", "mar"):
                    job.send(attempt(key), result(key))
            closed = finish(job, raw, *[(k, "r2" if restore else None) for k in labels])
        yield restore, split, pause, remote, old, changed, closed


def scoped(task, p, root):
    """Once typed as a scope change, no filing route can reclassify its target."""
    for i, (gap, group, rename, full) in enumerate(product(BITS, repeat=4)):
        raw = "寄送 PDF、CSV。保留预览。"
        start = dict(
            plan("pdf", "csv", "preview", pdf=dict(output="result"), csv=dict(output="result")),
            request=raw,
            brief=dict(pdf="寄送 PDF", csv="寄送 CSV", preview="保留预览"),
        )
        job = task(p, root, f"scoped{i}", start)
        for k in ("pdf", "csv"):
            job.send(attempt(k), result(k))
        change = "取消寄送 PDF、CSV。"
        raw += change
        job.send(
            result("pdf", "withdraw", request=raw if full else change, part=4, also={"csv": 5})
        )
        event = dict(
            op="add",
            origin="gap" if gap else "request",
            id="another",
            source="section",
            part=[4, 5] if group else 5,
            request=raw,
            affects=[],
            reason="separate",
            item=dict(accept="寄送CSV！" if rename else "寄送 CSV", output="result"),
        )
        admitted = job.accepts(event)
        closed = False
        if not admitted:
            job.send(attempt("preview"), result("preview"))
            closed = finish(
                job,
                raw,
                ("pdf", None),
                ("csv", None),
                ("preview", "r2"),
                ("pdf", None),
                ("csv", None),
            )
        yield gap, group, rename, full, admitted, closed


def delayed_changes(task, p, root):
    """A delayed response cannot consume the replacement half of an earlier instruction."""
    for i, (interleave, done, gap, paused) in enumerate(product(BITS, repeat=4)):
        raw = "交付PDF。维护检索。"
        job = task(
            p,
            root,
            f"delay{i}",
            dict(plan("pdf", "search", pdf=dict(output="result")), request=raw),
        )
        raw += "把PDF改成CSV。"
        job.send(attempt("pdf"), result("pdf", "withdraw", request=raw, part=3))
        if interleave:
            raw += "增加暗色主题。"
            job.send(
                dict(
                    op="add",
                    id="theme",
                    origin="request",
                    part=4,
                    request=raw,
                    source="more",
                    affects=[],
                    reason="independent",
                    item=dict(accept="theme"),
                )
            )
        if paused:
            job.send(dict(op="pause", evidence="hold"), dict(op="resume", evidence="now"))
        job.send(result("pdf", "progress", effect="done" if done else "absent"))
        add = dict(
            op="add",
            id="csv",
            origin="gap" if gap else "request",
            source="replacement",
            part=3,
            request=raw,
            affects=[],
            reason="new target",
            item=dict(accept="交付CSV"),
        )
        accepted = job.accepts(add)
        closed = False
        if accepted:
            for key in ["search"] + (["theme"] if interleave else []) + ["csv"]:
                job.send(attempt(key), result(key))
            entries = [("pdf", 1), ("search", 2), ("pdf", 3), ("csv", 3)] + (
                [("theme", 4)] if interleave else []
            )
            checks = [
                dict(
                    id=k,
                    part=n,
                    seen=f"confirmed {k} {n}",
                    shared="original replacement",
                    **(dict(status="withdraw") if k == "pdf" else dict(status="pass", build="r2")),
                )
                for k, n in entries
            ]
            closed = job.send(dict(op="finish", request=raw, audit=checks))["complete"]
        yield interleave, done, gap, paused, accepted, closed


def regenerations(task, p, root):
    """An interruption must not turn a local generation into an external submission."""
    for i, (sent, paused, moved, prior) in enumerate(product(BITS, repeat=4)):
        base = root / f"regen{i}"
        base.mkdir()
        file = base / "report.txt"
        job = task(
            p, base, "regen", plan("out", out=dict(output="file", expected_files=["report.txt"]))
        )
        job.send(
            attempt("out", **(dict(mode="submit") if sent else {})),
            result("out", "block", resume="disk"),
            result("out", "reopen"),
            result("out", "progress", evidence="receipt was inspected", effect="done"),
        )
        generate = attempt("out", method="regenerate")
        job.send(attempt("out", verify=True, method="inspect original"))
        job.send(result("out", "stalled", evidence="original missing"))
        recreated = job.accepts(generate)
        if recreated:
            job.send(result("out", "progress", evidence="recreated locally"))
        file.write_bytes(b"original")
        job.send(attempt("out", verify=True, method="check original"))
        job.send(result("out", evidence="verified generated file"), paths=[file])
        if prior:
            finish(job, "out", ("out", "r2"), paths=[file])
        file.unlink()
        job.send(result("out", "reopen"))
        if paused:
            job.send(dict(op="pause", evidence="hold"), dict(op="resume", evidence="restore"))
        resent = job.accepts(dict(generate, mode="submit"))
        local = not resent and job.accepts(generate)
        closed = False
        if not resent:
            if moved:
                file = base / "recovered" / "report.txt"
                file.parent.mkdir()
            if not local:
                job.send(attempt("out", verify=True, method="inspect recovered"))
            file.write_bytes(b"original")
            job.send(result("out", evidence="verified generated file"), paths=[file])
            closed = finish(job, "out", ("out", "r2"), paths=[file])
        yield sent, paused, moved, prior, recreated, resent, local, closed


def coherent(task, p, root):
    """Simultaneous and separate assignments obey the same directive."""
    for i, (full, joined, swapped, alias) in enumerate(product(BITS, repeat=4)):
        raw = "发送 PDF、CSV。"
        cancel = (
            "取消 PDF"
            + (("、" if alias else "，") if joined else "。")
            + ("CSV。" if joined else ("CSV 继续发送。" if swapped else "CSV 照常。"))
        )
        job = task(
            p,
            root,
            f"coherent{i}",
            dict(
                plan("pdf", "csv", pdf=dict(output="result"), csv=dict(output="result")),
                request=raw,
            ),
        )
        raw += cancel
        event = result(
            "pdf", "withdraw", request=raw if full else cancel, part=3, restates={"csv": 4}
        )
        if joined:
            event["also"] = {"csv": 4}
        if swapped and joined:
            event.pop("restates")
            event["part"] = [3, 4]
        admitted = job.accepts(event)
        if admitted and joined:
            yield full, joined, swapped, alias, True, False
            continue
        if not admitted:
            job.send(result("pdf", "withdraw", request=raw, part=3, also={"csv": 4}))
        else:
            job.send(attempt("csv"), result("csv"))
        current = ("csv", "r2" if admitted else None)
        cancelled = ("pdf", None)
        closed = finish(job, raw, cancelled, current, cancelled, current)
        yield full, joined, swapped, alias, admitted, closed


def reaffirmed(task, p, root):
    """Repeat the order itself, never its administrative history. Keep every condition."""
    for i, (remote, extended, revived, closed) in enumerate(product(BITS, repeat=4)):
        words = "寄送报表。" + ("仅周五发。" if extended else "")
        raw = words + "备份日志。"
        count = 2 if extended else 1
        mode = dict(output="result") if remote else {}
        initial = dict(
            plan("send", "backup", send=mode),
            request=raw,
            brief={"send": "寄送报表", "backup": "备份日志"},
            bindings={"send": list(range(1, count + 1)), "backup": [count + 1]},
        )
        job = task(p, root, f"again{i}", initial)
        labels = ["send"] * count + ["backup"]
        if revived:
            for operation, change in (("withdraw", "取消寄送。"), ("reopen", "恢复寄送。")):
                raw += change
                labels.append("send")
                job.send(result("send", operation, part=len(labels), request=raw))
        raw += "取消备份日志。寄送报表。"
        labels += ["backup", "send"]
        job.send(
            result(
                "backup",
                "withdraw",
                request=raw,
                part=len(labels) - 1,
                restates={"send": len(labels)},
            )
        )
        job.send(attempt("send"), result("send"))
        entries = [(k, "r2" if k == "send" else None) for k in labels]
        if closed:
            finish(job, raw, *entries)
        parts = list(range(len(labels) + 1, len(labels) + 1 + count))
        update = dict(
            op="add",
            origin="request",
            id="second",
            source="new",
            part=parts,
            request=raw + words,
            affects=[],
            reason="another order",
            item=dict(accept="寄送报表", **mode),
        )
        fragment = extended and job.accepts(dict(update, part=parts[0], request=raw + "寄送报表。"))
        created = not fragment and job.accepts(update)
        complete = False
        if created:
            job.send(attempt("second"), result("second"))
            complete = finish(job, raw + words, *entries, *([("second", "r2")] * count))
        yield remote, extended, revived, closed, fragment, created, complete


def predecessors(task, p, root):
    """The receipt for another recipient or a previous occurrence cannot pay this one."""
    for i, (paired, pending, renamed, paused) in enumerate(product(BITS, repeat=4)):
        words = "给甲乙各寄一份报告。" if paired else "打印一份报告。"
        name = "给甲寄报告" if paired else "打印一份报告"
        options = dict(output="result")
        brief = {"one": name}
        if paired:
            brief["two"] = "给乙寄报告"
        job = task(
            p,
            root,
            f"predecessors{i}",
            dict(plan(*brief, **{k: options for k in brief}), request=words, brief=brief),
        )

        def add(k, number):
            return dict(
                op="add",
                origin="request",
                request=words * number,
                id=k,
                part=number,
                source="order",
                affects=[],
                reason="another copy",
                item=dict(accept=name + ("！" if renamed and k == "next" else ""), output="result"),
            )

        if not paired:
            job.send(attempt("one"), result("one"), add("two", 2))
        key = "one" if paired else "two"
        job.send(attempt(key))
        if pending:
            job.send(result(key, "block", resume="check pending"))
        else:
            job.send(result(key))
        if paired:
            job.send(attempt("two"), result("two"))
        if paused:
            job.send(dict(op="pause", evidence="pause"), dict(op="resume", evidence="restore"))
        order = add("next", 2 if paired else 3)
        initial = job.accepts(order)
        if pending and initial:
            yield paired, pending, renamed, paused, True, False
            continue
        if pending:
            job.send(
                result(key, "reopen"),
                result(key, "progress", evidence="receipt", effect="done"),
                attempt(key, verify=True, method="read receipt"),
                result(key),
            )
            job.send(order)
        closed = False
        if initial or pending:
            job.send(attempt("next"), result("next"))
            checks = [
                dict(
                    id=k,
                    part=n,
                    status="pass",
                    build="r2",
                    seen="read " + k,
                    shared="independent recipients",
                )
                for k, n in zip(("one", "two", "next"), (1, 1, 2) if paired else (1, 2, 3))
            ]
            closed = job.send(dict(op="finish", request=order["request"], audit=checks))["complete"]
        yield paired, pending, renamed, paused, initial, closed


def additional_copies(task, p, root):
    """One destination cannot discharge two successive orders for a copy."""
    for i, (named, renamed, extra, reversed_check) in enumerate(product(BITS, repeat=4)):
        base = root / f"additional{i}"
        a, b, note = base / "a" / "raw.txt", base / "b" / "raw.txt", base / "readme"
        for path in (a, b, note):
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(path.name.encode())
        words = "另存一份结果文件 raw.txt。"
        label = "另存 raw.txt"
        spec = dict(output="file")
        if named:
            spec["expected_files"] = ["raw.txt"]
        job = task(p, base, "repeat", dict(plan("a", a=spec), request=words, brief={"a": label}))
        shared = [note] if extra else []
        job.send(attempt("a", mode="read"))
        job.send(result("a"), paths=[a] + shared)
        finish(job, words, ("a", "r2"), paths=[a] + shared)
        job.send(
            dict(
                op="add",
                origin="request",
                id="b",
                request=words * 2,
                part=2,
                source="new",
                affects=[],
                reason="independent copy",
                item=dict(spec, accept="另一份 raw.txt" if renamed else label),
            ),
            attempt("b", mode="read"),
        )
        duplicate = job.accepts(result("b"), paths=[a] + shared)
        if duplicate:
            yield named, renamed, extra, reversed_check, True, False, False
            continue
        job.send(result("b"), paths=[b] + shared)
        key = "a" if reversed_check else "b"
        job.send(result(key, "reopen"), attempt(key, mode="read"))
        reused = job.accepts(result(key), paths=[b if reversed_check else a] + shared)
        if reused:
            yield named, renamed, extra, reversed_check, False, True, False
            continue
        job.send(result(key), paths=[a if reversed_check else b] + shared)
        finish(job, words * 2, ("a", "r2"), ("b", "r2"), paths=[a, b] + shared)
        yield named, renamed, extra, reversed_check, False, False, job.view["complete"]


def mixed_orders(task, p, root):
    """An order may be one of several in a message. It is not the whole envelope."""
    for i, (file, group, first, reverse) in enumerate(product(BITS, repeat=4)):
        base = root / f"mixed{i}"
        a, b = base / "one" / "slip.md", base / "two" / "slip.md"
        for path in (a, b):
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"slip")
        item = dict(output="file", expected_files=["slip.md"]) if file else dict(output="result")
        words = "生成签收单。" + ("加水印。" if group else "")
        count = 1 + int(group)
        title = "生成签收单"
        pairs = [("copy", "r2")] * count
        job = task(
            p,
            base,
            "mixed",
            dict(
                plan("copy", copy=item),
                request=words,
                brief={"copy": title},
                bindings={"copy": list(range(1, count + 1))},
            ),
        )
        job.send(attempt("copy", mode="read"))
        job.send(result("copy"), paths=[a] if file else [])
        finish(job, words, *pairs, paths=[a] if file else [])
        raw = words + (words + "登记序列号。" if first else "登记序列号。" + words)
        start = count + 1 + int(not first)
        shared = dict(
            op="add",
            origin="request",
            request=raw,
            source="new",
            affects=[],
            reason="independent order",
        )
        copy = dict(
            shared,
            id="extra",
            part=list(range(start, start + count)),
            item=dict(accept=title, **item),
        )
        serial = dict(
            shared,
            id="serial",
            part=2 * count + 1 if first else count + 1,
            item=dict(accept="登记序列号"),
        )
        if reverse:
            job.send(serial)
        partial = group and job.accepts(dict(copy, part=start))
        accepted = not partial and job.accepts(copy)
        closed = False
        if accepted:
            if not reverse:
                job.send(serial)
            for _ in range(2):
                current = job.view["next"]
                job.send(attempt(current, mode="read"))
                job.send(result(current), paths=[b] if current == "extra" and file else [])
            extra = [("extra", "r2")] * count
            entry = [("serial", "r2")]
            closed = finish(
                job,
                raw,
                *pairs,
                *(extra + entry if first else entry + extra),
                paths=[a, b] if file else [],
            )
        yield file, group, first, reverse, partial, accepted, closed


def same_recipients(task, p, root):
    """A second round keeps the same owners; sharing the clause adds no third owner."""
    for i, (reverse, external, finished, paused) in enumerate(product(BITS, repeat=4)):
        names = dict(a="寄甲", b="寄乙")
        words = "给甲乙各寄一份报告。"
        out = dict(output="result") if external else {}
        job = task(
            p, root, f"recipients{i}", dict(plan(*names, a=out, b=out), request=words, brief=names)
        )
        job.send(attempt("a"), result("a"), attempt("b"), result("b"))
        seen = [dict(id=k, part=1, status="pass", build="r2", seen="receipt " + k) for k in names]
        if finished:
            job.send(dict(op="finish", request=words, audit=seen))

        def order(key, name):
            return dict(
                op="add",
                origin="request",
                request=words * 2,
                id=key,
                part=2,
                source="new",
                affects=[],
                reason="a second round",
                item=dict(out, accept=name),
            )

        first, second = ("b", "a") if reverse else ("a", "b")
        job.send(order("c", names[first]))
        if paused:
            job.send(dict(op="pause", evidence="pause"), dict(op="resume", evidence="restore"))
        invalid = job.accepts(order("other", "寄丙")) or job.accepts(order("again", names[first]))
        accepted = not invalid and job.accepts(order("d", names[second]))
        closed = False
        if accepted:
            job.send(attempt("c"), result("c"), attempt("d"), result("d"))
            audit = seen + [
                dict(id=k, part=2, status="pass", build="r2", seen="second receipt " + k)
                for k in ("c", "d")
            ]
            closed = job.send(dict(op="finish", request=words * 2, audit=audit))["complete"]
        yield reverse, external, finished, paused, invalid, accepted, closed


def many_places(task, p, root):
    """A third recipient cannot lend a missing copy to each of the other two in turn."""
    for i, (double, reverse, moved, extra, complete) in enumerate(product(BITS, repeat=5)):
        base = root / f"many{i}"

        def make(folder, name="manual"):
            f = base / folder / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"handbook")
            return f

        a, b, c = map(make, ("a", "b", "c"))
        rest = [make("second")] if double else []
        order = ("c", "b", "a") if reverse else ("a", "b", "c")
        original = {"a": [a] + rest, "b": [b], "c": [c]}
        specs = {
            k: dict(output="file", expected_files=["manual"] * len(v)) for k, v in original.items()
        }
        job = task(p, base, "three", plan(*order, **specs))
        for k in order:
            job.send(attempt(k))
            job.send(result(k), paths=original[k])
        job.send(result("a", "reopen"), attempt("a"))
        if not complete or moved:
            a.unlink()
        own = ([make("moved") if moved else a] if complete else []) + rest
        files = own + [b, c] + ([make("appendix", "note")] if extra else [])
        job.send(result("a"), paths=files)
        audit = [
            dict(id=k, part=n, status="pass", build="r2", seen="location " + k)
            for n, k in enumerate(order, 1)
        ]
        end = dict(op="finish", request="\n".join(order), audit=audit)
        accepted = job.accepts(end, paths=files)
        if not accepted:
            job.send(result("a", "reopen"), attempt("a"))
            repaired = [make("replacement")] + rest
            job.send(result("a"), paths=repaired + [b, c] + [f for f in files if f.name == "note"])
            restored = job.send(
                end, paths=repaired + [b, c] + [f for f in files if f.name == "note"]
            )["complete"]
        else:
            restored = accepted
        yield double, reverse, moved, extra, complete, accepted, restored


def repair_names(task, p, root):
    """A repair may repeat the parent's criterion. It is never a second user order."""
    for i, (sent, nested, similar, paused, new_build) in enumerate(product(BITS, repeat=5)):
        text = "提交报表。"
        title = "提交报表"
        job = task(
            p,
            root,
            f"names{i}",
            dict(plan("share", share=dict(output="result")), request=text, brief=dict(share=title)),
        )
        if sent:
            job.send(attempt("share"), result("share"))
        build = "r3" if new_build else "r2"

        def fix(k, parent):
            return dict(
                op="add",
                id=k,
                parent=parent,
                origin="bug",
                item=dict(accept=title if similar else "纠正金额"),
                source="incorrect total",
            )

        job.send(fix("repair", "share"))
        if nested:
            job.send(fix("cause", "repair"), attempt("cause", build), result("cause"))
        if paused:
            job.send(dict(op="pause", evidence="pause"), dict(op="resume", evidence="ready"))
        job.send(attempt("repair", build), result("repair"))
        offered = job.view["next_step"].get("mode") != "read" and not job.view["next_step"].get(
            "verify"
        )
        sent_now = job.accepts(attempt("share", build))
        closed = False
        if sent_now != (sent and not new_build):
            if not sent_now:
                job.send(attempt("share", verify=True, method="read receipt"))
            job.send(result("share", evidence="independently verified amount"))
            checks = [
                dict(
                    part=1,
                    id=k,
                    status="pass",
                    build=build,
                    seen="checked " + k,
                    shared="same report",
                )
                for k in ["share", "repair"] + (["cause"] if nested else [])
            ]
            closed = job.send(dict(op="finish", request=text, audit=checks))["complete"]
        yield sent, nested, similar, paused, new_build, offered, sent_now, closed


def other_files(task, p, root):
    """New independent destinations are explicit even when the recipient and words change."""
    for i, (named, partial, shared, reverse) in enumerate(product(BITS, repeat=4)):
        base = root / f"offices{i}"

        def make(place, name):
            f = base / place / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(name.encode())
            return f

        a, b = make("a", "daily.csv"), make("b", "daily.csv")
        extra = [make("b", "local.csv")] if partial else []
        guide = [make("a", "notice")] if shared else []
        spec = dict(output="file")
        first = dict(spec, expected_files=["daily.csv"] if named else 1)
        second = dict(
            spec,
            expected_files=["daily.csv"] + ["local.csv"] * int(partial)
            if named
            else 1 + int(partial),
        )
        raw = "给甲交付日报。"
        job = task(
            p, base, "offices", dict(plan("a", a=first), brief={"a": "甲部门日报"}, request=raw)
        )
        job.send(attempt("a", mode="read"))
        job.send(result("a"), paths=[a] + guide)
        finish(job, raw, ("a", "r2"), paths=[a] + guide)
        raw += "另存一份给乙部门。"
        job.send(
            dict(
                op="add",
                origin="request",
                id="b",
                item=dict(second, accept="乙部门独立副本"),
                source="new",
                request=raw,
                part=2,
                affects=[],
                reason="independent delivery",
            ),
            attempt("b", mode="read"),
        )
        reused = job.accepts(result("b"), paths=[a] + extra + guide)
        if reused:
            yield named, partial, shared, reverse, True, False, False
            continue
        job.send(result("b"), paths=[b] + extra + guide)
        key = "a" if reverse else "b"
        job.send(result(key, "reopen"), attempt(key, mode="read"))
        dropped = job.accepts(result(key), paths=([b] if reverse else [a] + extra) + guide)
        done = False
        if not dropped:
            job.send(result(key), paths=([a] if reverse else [b] + extra) + guide)
            done = finish(job, raw, ("a", "r2"), ("b", "r2"), paths=[a, b] + extra + guide)
        yield named, partial, shared, reverse, reused, dropped, done


def initial_places(task, p, root):
    """Minimum independent assignments matter before a previous manifest even exists."""
    for i, (named, blocked, extra, reverse) in enumerate(product(BITS, repeat=4)):
        base = root / f"initialplaces{i}"

        def file(folder, name="daily"):
            f = base / folder / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(name.encode())
            return f

        a, b, c = file("a"), file("b"), file("c")
        note = [file("c", "attachment")] if extra else []
        order = ("c", "b", "a") if reverse else ("a", "b", "c")
        spec = dict(output="file", expected_files=["daily"] if named else 1)
        job = task(p, base, "initial", plan(*order, a=spec, b=spec, c=spec))
        paths = {"a": [a] if blocked else [a, b], "b": [a], "c": [c] + note}
        for k in order:
            job.send(attempt(k))
            job.send(result(k), paths=paths[k])
        audit = [
            dict(id=k, part=n, status="pass", build="r2", seen="independent " + k)
            for n, k in enumerate(order, 1)
        ]
        end = dict(op="finish", request="\n".join(order), audit=audit)
        files = list(dict.fromkeys(f for k in order for f in paths[k]))
        accepted = job.accepts(end, paths=files)
        if not accepted:
            next(row for row in audit if row["id"] == "b")["shared"] = (
                "checked approval to use a common location for the two teams"
            )
        explained = accepted or job.accepts(end, paths=files)
        yield named, blocked, extra, reverse, accepted, explained


def source_deliveries(task, p, root):
    """One source can feed both a check and a copy. Only the copy needs a new location."""
    for i, (derived, reuse, separate, reverse, promised) in enumerate(product(BITS, repeat=5)):
        base = root / f"independent{i}"

        def file(folder, name="report"):
            path = base / folder / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(name.encode())
            return path

        a = file("a")
        b = file("b") if separate else a
        c = file("c", "index") if derived else a if reuse else file("c")
        keys = ("b", "a", "c") if reverse else ("a", "b", "c")
        files = dict(a=a, b=b, c=c)
        specs = {k: dict(output="file", expected_files=[v.name]) for k, v in files.items()}
        if not promised:
            specs["c"] = dict(output="result")
        specs["c"]["needs"] = ["a"]
        job = task(p, base, "source", plan(*keys, **specs))
        for k in keys:
            job.send(attempt(k))
            attrs = dict(derived="index of original") if derived and k == "c" else {}
            job.send(result(k, **attrs), paths=[files[k]])
        checks = [
            dict(id=k, part=n, status="pass", build="r2", seen=k + " received")
            for n, k in enumerate(keys, 1)
        ]
        end = dict(op="finish", request="\n".join(keys), audit=checks)
        paths = list(dict.fromkeys(files.values()))
        accepted = job.accepts(end, paths=paths)
        if promised and a == c:
            checks[-1]["shared"] = "explicitly approved a and c sharing the same destination"
        explained = accepted or job.accepts(end, paths=paths)
        restored = explained
        if not explained:
            b = file("b")
            job.send(result("b", "reopen"), attempt("b"))
            job.send(result("b", evidence="restored second location"), paths=[b])
            restored = job.accepts(end, paths=list(dict.fromkeys((a, b, c))))
        yield derived, reuse, separate, reverse, promised, accepted, explained, restored


def distinct_verbs(task, p, root):
    """A comma does not choose between a parallel cancellation and an independent clause."""
    for i, (full, second, west, reverse) in enumerate(product(BITS, repeat=4)):
        keep = ("CSV 按原计划" if reverse else "保留 CSV") if second else "CSV"
        raw = "导出 PDF。" + keep + "。"
        join = ("；" if reverse else "、") if west else ("，" if reverse else ",")
        change = "取消 PDF" + join + keep + "。"
        job = task(
            p,
            root,
            f"verb{i}",
            dict(plan("pdf", "csv"), request=raw, brief=dict(pdf="导出 PDF", csv=keep)),
        )
        event = result("pdf", "withdraw", request=raw + change if full else change, part=3)
        if second:
            job.send(dict(event, restates={"csv": 4}))
        else:
            job.send(dict(event, also={"csv": 4}))
        inferred = ("csv" in job.view["withdrawn"]) == second
        if second:
            job.send(attempt("csv"), result("csv"))
        pair = [("pdf", None), ("csv", "r2" if second else None)]
        closed = finish(job, raw + change, *pair, *pair)
        yield full, second, west, reverse, inferred, closed


def added_terms(task, p, root):
    """Qualifying a new request does not verify the previous submission."""
    for i, (extended, closed, blocked, paused) in enumerate(product(BITS, repeat=4)):
        raw = "发布年报。"
        job = task(
            p,
            root,
            f"pending{i}",
            dict(plan("a", a=dict(output="result")), request=raw, brief={"a": "发布年报"}),
        )
        job.send(attempt("a"), result("a", "progress", effect="done"))
        if blocked:
            job.send(result("a", "block", evidence="service offline", resume="check the receipt"))
        if paused:
            job.send(dict(op="pause", evidence="pause"), dict(op="resume", evidence="resume"))
        extra = raw + ("格式照旧。" if extended else "")
        event = dict(
            op="add",
            origin="request",
            id="b",
            part=[2, 3] if extended else 2,
            source="new",
            affects=[],
            reason="independent",
            item=dict(accept="发布年报", output="result"),
            request=raw + extra,
        )
        before = job.accepts(event)
        if before:
            yield extended, closed, blocked, paused, True, False
            continue
        if blocked:
            job.send(result("a", "reopen", evidence="service restored"))
        job.send(
            attempt("a", verify=True, method="read"),
            result("a", evidence="downloaded and verified"),
        )
        if closed:
            finish(job, raw, ("a", "r2"))
        job.send(event, attempt("b"), result("b"))
        passed = finish(job, raw + extra, ("a", "r2"), *([("b", "r2")] * (1 + int(extended))))
        yield extended, closed, blocked, paused, before, passed


def historical_files(task, p, root):
    """An old receipt must be checked against the inputs at that delivery, not the new build."""
    for i, (wrong, renamed, paused, same) in enumerate(product(BITS, repeat=4)):
        base = root / f"receipts{i}"

        def make(folder, data, name="index.zip"):
            path = base / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return path

        old = make("old", b"old")
        new = make("new", b"new" if not same else b"old")
        output = "artifact.zip" if renamed else "index.zip"
        receipt = make("kiosk", new.read_bytes() if wrong else old.read_bytes(), output)
        first = dict(output="file", expected_files=["index.zip"])
        last = dict(output="result", needs=["pkg"], expected_files=[output])
        job = task(p, base, "kiosk", plan("pkg", "east", pkg=first, east=last))
        job.send(attempt("pkg", "r1"))
        job.send(result("pkg"), paths=[old])
        job.send(
            attempt("east", "r1", mode="submit"),
            result("east", "progress", effect="done"),
            result("pkg", "reopen"),
            attempt("pkg", "r2"),
        )
        job.send(result("pkg", evidence="new release"), paths=[new])
        if paused:
            job.send(dict(op="pause", evidence="pause"), dict(op="resume", evidence="resume"))
        job.send(attempt("east", "r1", verify=True, method="read prior"))
        accepted = job.accepts(result("east", evidence="prior at kiosk"), paths=[receipt])
        if not accepted:
            receipt.write_bytes(old.read_bytes())
            job.send(result("east", evidence="actual prior at kiosk"), paths=[receipt])
        ready = job.view["next"] == "east" and not job.view["complete"]
        job.send(attempt("east", "r2", mode="submit"))
        target = make("delivered", new.read_bytes(), output)
        job.send(result("east", evidence="current at kiosk"), paths=[target])
        closed = finish(job, "pkg\neast", ("pkg", "r2"), ("east", "r2"), paths=[new, target])
        yield wrong, renamed, paused, same, accepted, ready, closed


def shared_directives(task, p, root):
    """A single revision either applies every named decision or applies none."""
    for i, (restore, reverse, separate, extra) in enumerate(product(BITS, repeat=4)):
        names = ["east", "west"] + (["south"] if extra else [])
        initial = plan(*names, **{k: dict(output="result") for k in names})
        initial["request"] = "寄送日报和月报。" if not extra else "Deliver all three reports."
        job = task(p, root, f"batch{i}", initial)
        raw = initial["request"]
        order = names[::-1] if reverse else names
        pairs = [(1, k) for k in names]
        atomic, bound, denied = True, True, True
        for role, phrase in [
            ("withdraw", "一份也别再发了。"),
            ("reopen", "按刚才商量的全部恢复。"),
        ][: 1 + int(restore)]:
            first = 1 + max(n for n, _ in pairs)
            raw += "\n" + (phrase if not separate else "".join(phrase for _ in names))
            parts = {k: first + (n if separate else 0) for n, k in enumerate(order)}
            pairs.extend((n, k) for k, n in parts.items())
            others = {k: parts[k] for k in order[1:]}
            data = result(order[0], role, request=raw, part=first, also=others)
            rev = job.view["rev"]
            invalid = dict(others)
            invalid[order[-1]] = 1
            atomic &= not job.accepts(dict(data, also=invalid))
            job.send(data)
            saved = p.ledger(root, job.name)
            atomic &= saved["rev"] == rev + 1
            bound &= all(saved["bindings"][k][-1] == n for k, n in parts.items())
            if role == "withdraw":
                denied &= all(not job.accepts(attempt(k, mode="submit")) for k in names)
            else:
                bound &= not saved.get("withdrawn")
        if restore:
            for k in names:
                job.send(attempt(k), result(k))
        audit = [
            dict(
                id=k,
                part=n,
                shared="same directive",
                seen=f"checked {n} {k}",
                **(dict(status="pass", build="r2") if restore else dict(status="withdraw")),
            )
            for n, k in pairs
        ]
        end = dict(op="finish", request=raw, audit=audit)
        missed = job.accepts(dict(end, audit=audit[:-1]))
        closed = not missed and job.send(end)["complete"]
        yield restore, reverse, separate, extra, atomic, bound, denied, missed, closed
