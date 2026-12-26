"""Project the actual input and persisted answer at every step of a bounded history."""

from itertools import product
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from proofs.records import BITS, attempt


def boolean(b):
    return "true" if b else "false"


def plan(*ids, **items):
    return dict(
        goal="Trace",
        source="fixture",
        request="\n".join(ids),
        brief={k: k for k in ids},
        items=items,
    )


def result(key, op="pass", evidence="observed result", **extra):
    return dict(op=op, id=key, evidence=evidence, **extra)


def run(progress, root, job, initial, steps, keys, project):
    """A rejected write must leave the entire previous record intact, including the attempt."""
    ledger = progress.ledger
    previous = ledger(root, job, 0, initial)
    saved = ledger(root, job)
    points = []
    for command in steps:
        event = dict(command)
        files = event.pop("paths", [])
        term = project(event, files)
        if previous.get("lesson") and event["op"] == "pass":
            event["applied"] = "read back the actual output"
        revision = previous["rev"]
        try:
            written = ledger(root, job, revision, event, paths=files)
        except progress.Stop:
            ok = False
            written = previous
        else:
            ok = True
        read = ledger(root, job)
        if (not ok and read != saved) or read["rev"] != revision + int(ok):
            raise ValueError(f"{job} step {revision}: revision or rollback failed")
        if any(
            written.get(k) != read.get(k)
            for k in (
                "action",
                "next",
                "remaining",
                "blocked",
                "complete",
                "confirm_effect",
                "verify_only",
            )
        ):
            raise ValueError(f"{job} step {revision}: inconsistent readback")
        action = read["action"]
        if action not in ("pause", "inspect", "work", "change", "review", "blocked", "deliver"):
            raise ValueError(f"{job} step {revision}: unexpected decision")
        if read["complete"] != (action == "deliver"):
            raise ValueError(f"{job} step {revision}: completion disagrees with decision")
        selected = keys.index(read["next"]) + 1 if read["next"] is not None else 0
        points.append(f"⟨{term}, {boolean(ok)}, .{action}, {selected}⟩")
        previous, saved = written, read
    return "[" + ", ".join(points) + "]"


def scopes():
    ids = ("pdf", "font", "editor")
    initial = plan("pdf")
    bug = dict(
        op="add",
        id="font",
        origin="bug",
        source="glyph",
        parent="pdf",
        item=dict(accept="glyph", kind="risk"),
    )

    def encode(e, files):
        if e["op"] == "withdraw":
            return ".cancel " + boolean(e["request"] != initial["request"])
        if e["op"] == "add":
            if e["origin"] == "bug":
                return ".bug"
            link = "dependent" if "needs" in e["item"] else "ordered"
            return ".add ." + ("idea" if e["origin"] == "idea" else link)
        return {"try": ".beginFix", "pass": ".fixed", "block": ".offline", "reopen": ".restore"}[
            e["op"]
        ]

    for relation, state, reverse in product(
        ("idea", "needs", "after"), ("open", "passed", "blocked"), BITS
    ):
        steps = [bug, result("pdf", "withdraw", request=initial["request"])]
        if state == "blocked":
            steps.append(result("font", "block", resume="connect"))
        if state == "passed":
            steps.extend([attempt("font"), result("font")])
        correction = "Cancel PDF" if relation == "idea" else "Cancel PDF. Add editor."
        cancel = result("pdf", "withdraw", request=correction)
        item = {"accept": "editor", "after" if relation == "after" else "needs": ["font"]}
        add = dict(op="add", id="editor", item=item, source="edit", origin="idea")
        if relation != "idea":
            add.update(origin="request", request=correction, affects=[], reason="independent")
        steps.extend([cancel, add] if reverse else [add, cancel])
        steps.extend([attempt("font"), result("font"), result("pdf", "reopen")])
        yield initial, steps, ids, encode, ""


def publications():
    ids = ("report", "ship")
    initial = plan(*ids, ship=dict(output="result", needs=["report"]))
    correction = "Cancel report"

    def encode(e, files):
        if e["op"] == "try":
            if e["id"] == "report":
                return ".readReport"
            if e.get("verify"):
                return ".verify"
            return ".repeatOp" if e["method"] == "resubmit" else ".submit"
        if e["op"] == "pass":
            return ".acceptedReport" if e["id"] == "report" else ".acknowledge"
        if e["op"] == "progress":
            return ".found" if e["effect"] == "done" else ".notFound"
        return {
            "pause": ".hold",
            "resume": ".resume",
            "withdraw": ".cancel",
            "detach": ".detach",
            "block": ".disconnected",
            "reopen": ".reconnect",
            "stalled": ".noNews",
            "finish": ".close",
        }[e["op"]]

    for pause, offline, done in product(BITS, repeat=3):
        detach = result("ship", "detach", parent="report")
        repeat = attempt("ship", method="resubmit")
        verify = attempt("ship", method="read back", verify=True)
        steps = [
            attempt("report"),
            result("report"),
            attempt("ship"),
            result("report", "withdraw", request=correction),
            detach,
            repeat,
            result("ship", "stalled"),
            result("ship"),
        ]
        if pause:
            steps.extend(
                [dict(op="pause", evidence="hold"), repeat, dict(op="resume", evidence="resume")]
            )
        if offline:
            steps.extend(
                [result("ship", "block", resume="check service"), result("ship", "reopen"), repeat]
            )
        steps.extend(
            [
                result(
                    "ship",
                    "progress",
                    effect="done" if done else "absent",
                    evidence="receipt found" if done else "request absent",
                ),
                detach,
                repeat,
                verify,
                result("ship"),
                dict(
                    op="finish",
                    request=initial["request"] + "\n" + correction,
                    audit=[
                        dict(part=1, id="report", status="withdraw", seen="report removed"),
                        dict(part=2, id="ship", status="pass", seen="live release", build="r2"),
                        dict(
                            part=3,
                            id="report",
                            status="withdraw",
                            seen="scope read back",
                            shared="report cancelled",
                        ),
                    ],
                ),
            ]
        )
        yield initial, steps, ids, encode, ""


def copies(root):
    a, b, wrong, third = [root / folder / "app.zip" for folder in ("a", "b", "old", "extra")]
    for path in (a, b, wrong, third):
        path.parent.mkdir()
        path.write_bytes(b"old" if path == wrong else b"candidate")

    for depth in range(4):
        keys = ["qa", *[f"gate{i}" for i in range(depth)], "ship"]
        chain = {k: {"needs": [before]} for before, k in zip(keys, keys[1:])}
        chain["qa"] = dict(output="file")
        chain["ship"]["output"] = "file"
        initial = plan(*keys, **chain)
        steps = []
        for key in keys:
            steps.append(attempt(key))
            if key == "ship":
                steps.append(result(key, paths=[wrong]))
            steps.append(result(key, paths=[a] if key == "qa" else [b] if key == "ship" else []))
        audit = [
            dict(part=i, id=k, status="pass", seen="read " + k, build="r2")
            for i, k in enumerate(keys, 1)
        ]
        for files in ([a], [b], [a, a], [a, third], [b, a]):
            steps.append(dict(op="finish", request=initial["request"], audit=audit, paths=files))

        def encode(e, files):
            if e["op"] == "finish":
                sources = [{a: ".candidate", b: ".publicCopy"}.get(f, ".elsewhere") for f in files]
                return ".finish [" + ", ".join(sources) + "]"
            index = keys.index(e["id"]) + 1
            if e["op"] == "try":
                return f".visit {index}"
            same = all(file.read_bytes() == a.read_bytes() for file in files)
            return f".save {index} {boolean(same)}"

        yield initial, steps, keys, encode, str(len(keys)) + " "


def retries():
    def encode(e, files):
        if e["op"] == "try":
            flags = (e["build"] == "r3", e.get("full", False), e["method"] == "other")
            return ".run ⟨" + ", ".join(map(boolean, flags)) + "⟩"
        if e["op"] in ("block", "reopen"):
            return ".offline" if e["op"] == "block" else ".restore"
        return ".record ." + ("passed" if e["op"] == "pass" else e["op"])

    for outcome, new, full, method in product(
        ("block", "pass", "sample", "progress"), BITS, BITS, BITS
    ):
        steps = [
            attempt("scan"),
            result("scan", outcome, **({"resume": "online"} if outcome == "block" else {})),
        ]
        if outcome in ("block", "pass"):
            steps.append(result("scan", "reopen", evidence="restored"))
        steps.extend(
            [
                attempt(
                    "scan",
                    "r3" if new else "r2",
                    full=full,
                    method="other" if method else "compare",
                ),
                result("scan"),
            ]
        )
        yield plan("scan"), steps, ("scan",), encode, ""


def late():
    ids = ("input", "build", "publish")

    def encode(e, files):
        index = ids.index(e["id"]) + 1
        if e["op"] == "add":
            return ".release"
        if e["op"] == "try":
            return f".startTask {index} {boolean('build' in e)}"
        return f".passed {index}"

    for stamped in BITS:
        initial = plan("input", "build", build=dict(needs=["input"]))
        first = attempt("input")
        if not stamped:
            first.pop("build")
        steps = [
            first,
            result("input"),
            attempt("build"),
            result("build"),
            dict(
                op="add",
                id="publish",
                origin="request",
                request="publish",
                source="new delivery",
                affects=[],
                reason="output only",
                item=dict(accept="publish", output="result", needs=["build"]),
            ),
        ]
        if not stamped:
            steps.extend(
                [
                    attempt("publish"),
                    first,
                    attempt("input"),
                    result("input"),
                    attempt("build"),
                    result("build"),
                ]
            )
        steps.extend([attempt("publish"), result("publish")])
        yield initial, steps, ids, encode, ""


def histories(progress):
    with (
        TemporaryDirectory() as folder,
        patch.dict(os.environ, CODEX_HOME=str(Path(folder) / "user")),
    ):
        root = Path(folder) / "project"
        root.mkdir()
        for name, cases in (
            ("scope", scopes()),
            ("pending", publications()),
            ("copies", copies(root)),
            ("retry", retries()),
            ("late", late()),
        ):
            group = []
            for i, (initial, steps, keys, project, args) in enumerate(cases):
                observed = run(progress, root, f"{name}{i}", initial, steps, keys, project)
                group.append(f"Histories.{name} {args}{observed}")
            yield name, group
