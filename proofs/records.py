"""Differential inputs for the shipping progress, transition and ledger entry points."""

from itertools import product
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

BITS = (False, True)
STEPS = {
    "todo": "open",
    "stalled": "stalled",
    "passed": "pass",
    "blocked": "block",
    "withdrawn": "withdraw",
    "idea": "open",
}


def views(progress):
    # Fixed task order. Vary dependency, status, urgency, pause and unfinished attempts.
    for a, b, link in product(tuple(STEPS)[:-1], STEPS, ("free", "after", "needs")):
        if link == "needs" and b == "passed" and a != "passed":
            continue  # invalid record, separately rejected by the public summary
        for urgent, paused, pending, reviewed in [
            (False, False, False, False),
            (True, False, False, False),
            (False, False, False, True),
            (False, True, False, False),
            (False, False, True, False),
        ]:
            if pending and a not in ("todo", "stalled"):
                continue
            left = dict(kind="risk" if urgent else "must", state=STEPS[a], accept="A")
            right = dict(kind="idea" if b == "idea" else "must", state=STEPS[b], accept="B")
            if link != "free":
                right[link] = ["a"]
            state = dict(
                goal="pair",
                brief={"a": "A"} if b == "idea" else {"a": "A", "b": "B"},
                items={"a": left, "b": right},
                paused=paused,
                attempt={"id": "a"} if pending else None,
                review=reviewed,
            )
            result = progress.summary("pair", 1, state)
            target = {None: "none", "a": "left", "b": "right"}[result["next"]]
            yield (
                a,
                b,
                link,
                urgent,
                paused,
                pending,
                reviewed,
                result["action"],
                target,
                result["complete"],
                *(k in result[f] for f in ("remaining", "blocked") for k in ("a", "b")),
            )


def attempt(key, build="r2", method="compare", **extra):
    return dict(
        op="try",
        id=key,
        build=build,
        method=method,
        why="handoff",
        yes="accept",
        no="repair",
        **extra,
    )


def trials(acceptance):
    for needs, urgent, explained, same, full, sample in product(BITS, repeat=6):
        state = acceptance.start(
            dict(
                goal="trial",
                source="fixture",
                brief={"a": "A", "b": "B"},
                items={
                    "a": dict(kind="risk" if urgent else "must"),
                    "b": dict(output="result", needs=["a"] if needs else []),
                },
            )
        )
        if needs:
            state["items"]["a"].update(state="pass", build="r2" if same else "r1")
        state["items"]["b"]["sample"] = "r2" if sample else "r1"
        event = attempt("b", full=full)
        if explained:
            event["instead"] = "independent first"
        try:
            acceptance.apply_checked(state, event)
            allowed = state.get("attempt") == event
        except acceptance.Stop:
            allowed = False
        yield needs, urgent, explained, same, full, sample, allowed


def closings(progress):
    # Exercise actual SQLite writes/replay. Never open the maintainer's progress database.
    with TemporaryDirectory() as temp, patch.dict(os.environ, CODEX_HOME=str(Path(temp) / "user")):
        app = Path(temp) / "app"
        app.mkdir()
        request = "Publish. Install."
        cases = product(
            ("omitted", "offline", "installed"),
            BITS,
            ("missing", "oldBuild", "offline", "installed", "reused", "swapped", "extra"),
        )
        for index, (local, reread, claim) in enumerate(cases):
            job = f"review{index}"
            brief = {"release": "release"}
            if local != "omitted":
                brief["device"] = "device"
            plan = dict(goal="release", source="fixture", request=request, brief=brief)
            revision = progress.ledger(app, job, 0, plan)["rev"]
            for key in brief:
                if key == "device" and local == "offline":
                    events = [dict(op="block", id=key, evidence="no device", resume="reconnect")]
                else:
                    events = [attempt(key), dict(op="pass", id=key, evidence="observed " + key)]
                for event in events:
                    revision = progress.ledger(app, job, revision, event)["rev"]
            audit = [
                dict(part=1, id="release", status="pass", seen="package read back", build="r2")
            ]
            # Isolate the changed assignment. A stale version would mask a missing check.
            if claim != "missing":
                second = dict(part=2, id="device", seen="device result", status="block")
                if claim != "offline":
                    second.update(status="pass", build="r1" if claim == "oldBuild" else "r2")
                if claim == "reused":
                    second.update(id="release", shared="same version")
                if claim == "swapped":
                    audit[0]["id"], second["id"] = second["id"], audit[0]["id"]
                audit.append(second)
                if claim == "extra":
                    audit.append(
                        dict(second, id="release", shared="same version", seen="checksum ok")
                    )
            event = dict(op="finish", request=request if reread else "Publish", audit=audit)
            try:
                view = progress.ledger(app, job, revision, event)
            except progress.Stop:
                if progress.ledger(app, job)["rev"] != revision:
                    raise ValueError(f"{job}: a rejected review was saved")
                outcome = "reject"
            else:
                persisted = progress.ledger(app, job)
                if any(view[f] != persisted[f] for f in ("action", "remaining", "complete", "rev")):
                    raise ValueError("read and write disagree")
                outcome = view["action"]
            # Project actual IDs and claims. Do not assume that clause 2 names the install.
            a, *rest = event["audit"]
            b = rest[0] if rest else {}
            yield (
                local,
                event["request"] == request,
                a["id"],
                b.get("id", "missing"),
                b.get("status") == "block",
                b.get("build") == "r2",
                len(rest) > 1,
                outcome,
            )


def clauses(acceptance, progress):
    """Only booleans and fixed constructors go into the kernel, never user text."""
    from proofs.changes import changes

    for name, rows in (
        ("view", views(progress)),
        ("trial", trials(acceptance)),
        ("closing", closings(progress)),
        *changes(progress),
    ):
        group = []
        for row in rows:
            args = []
            for x in row:
                if type(x) is bool:
                    args.append(str(x).lower())
                elif isinstance(x, str) and x.isascii() and x.isalpha():
                    args.append("." + x)
                else:
                    raise ValueError(f"invalid {name} result: {x!r}")
            group.append("Records." + name + " " + " ".join(args))
        if not group:
            raise ValueError(f"no {name} records")
        yield name, group

    from proofs.histories import histories
    from proofs.continuity import retry_histories

    yield from histories(progress)
    yield "frontier", list(retry_histories(progress))
