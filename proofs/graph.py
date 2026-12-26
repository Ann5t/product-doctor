"""Traverse a real single-release workflow, including forbidden edges and recovery."""

from collections import deque
from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from proofs.histories import boolean, plan, result
from proofs.records import attempt


def command(e):
    """Encode the event actually submitted, with no separately supplied model step."""
    if e["op"] == "try":
        if e.get("verify"):
            return "verify"
        return "repeatOp" if e["method"] == "resubmit" else "submit"
    if e["op"] == "progress":
        return e.get("effect", "report")
    if e["op"] == "reopen":
        return "reinstate" if "request" in e else "restore"
    return {
        "pause": "hold",
        "resume": "resume",
        "withdraw": "cancel",
        "add": "idea",
        "first": "select",
        "detach": "unlink",
        "adopt": "adopt",
        "block": "offline",
        "stalled": "noNews",
        "sample": "sample",
        "finish": "close",
        "pass": "accept",
    }[e["op"]]


def inputs(state, index, source):
    """One concrete input per command, plus the distinct ways to try or report."""

    def outcome(op, **fields):
        return result("ship", op, evidence=f"record {index}", **fields)

    row = state["items"]["ship"]
    status = row.get("state")
    audit = [
        dict(part=i, id="ship", status=status, seen=f"observation {i}", shared="same release")
        for i in range(1, len(state["anchors"]) + 1)
    ]
    if status == "pass":
        for entry in audit:
            entry["build"] = "r2"
    # Use the actual original texts from this witness, including cancellations and restorations.
    yield attempt("ship", method="publish")
    yield attempt("ship", method="resubmit")
    yield attempt("ship", method=f"inspect {index}", verify=True)
    yield outcome("progress", effect="done")
    yield outcome("progress", effect="absent")
    yield outcome("progress")
    yield outcome("stalled")
    yield outcome("sample")
    yield outcome("pass")
    yield outcome("block", resume="reconnect")
    yield outcome("reopen")
    yield outcome("reopen", request=f"resume{len(audit)}")
    yield outcome("withdraw", request=f"cancel{len(audit)}")
    yield dict(
        op="finish",
        request=source,
        audit=audit,
    )
    yield dict(op="pause", evidence="hold")
    yield dict(op="resume", evidence="resume")
    yield dict(
        op="add",
        origin="idea",
        source="later",
        id=f"idea{index}",
        item=dict(accept="print", output="file"),
    )
    yield outcome("first")
    yield outcome("detach", parent="absent")
    yield dict(op="adopt", brief={"ship": "ship"})


def observe(view):
    """Read public fields directly. Do not ask the code under test to classify a phase."""
    row = view["items"]["ship"]
    area = {"block": "blocked", "withdraw": "withdrawn"}.get(row.get("state"), "live")
    if row.get("scope_block"):
        if area != "withdrawn" or row.get("pending") or not row["scope_block"].get("resume"):
            raise ValueError("orphaned environmental blocker")
        area = "suspended"
    if row.get("receipt_block"):
        if area != "withdrawn" or not row.get("pending"):
            raise ValueError("orphaned receipt blocker")
        area = "stranded"
    attempt_ = view.get("attempt") or row.get("pending")
    if attempt_:
        if attempt_.get("build") != "r2":
            raise ValueError("lost release identity")
        if attempt_.get("interrupted"):
            mark = "unknown"
        elif attempt_.get("verify"):
            mark = "checking"
        else:
            mark = "sent"
    elif row.get("state") == "pass":
        mark = "passed"
    elif "verify_only" in row:
        mark = "stalled" if row.get("state") == "stalled" else "due"
    elif row.get("applied_builds"):
        mark = "known"
    else:
        mark = "fresh"
    paused, reviewed = bool(view.get("paused")), bool(view.get("review"))
    if view["complete"] != (view["action"] == "deliver"):
        raise ValueError("completion drift")
    if bool(row.get("applied_builds")) != (
        mark in ("known", "passed", "due", "stalled", "checking")
    ):
        raise ValueError("confirmed release was forgotten")
    node = f"⟨.{mark}, .{area}, {boolean(paused)}, {boolean(reviewed)}⟩"
    flags = (
        view["next"] == "ship",
        "ship" in view["remaining"],
        "ship" in view["blocked"],
        view.get("confirm_effect", False),
        view.get("verify_only", False),
    )
    return node, f"⟨.{view['action']}, {', '.join(map(boolean, flags))}⟩"


def recommendation(view):
    """Ordinary progress at the fixture's known r2, with environment responses supplied."""
    action = view["action"]
    if action in ("work", "change"):
        step = view.get("next_step", {})
        if step.get("op") != "try" or step.get("id") != "ship" or step.get("build", "r2") != "r2":
            raise ValueError("no usable proposal for release")
        prior = view.get("applied_builds", []) + view.get("observed_builds", [])
        return "verify" if step.get("verify") or "r2" in prior else "submit"
    if action == "inspect":
        return (
            "done" if view.get("confirm_effect") or not view["attempt"].get("verify") else "accept"
        )
    return {"pause": "resume", "blocked": "restore", "review": "close", "deliver": None}[action]


def successors(p, state, path, ops):
    index = len(path) + 1
    source = "\n".join(
        [
            "ship",
            *(e["request"] for e in path if e["op"] in ("withdraw", "reopen") and "request" in e),
        ]
    )
    commands = list(inputs(state, index, source))
    if {e["op"] for e in commands} != set(ops):
        raise ValueError("every command must be exercised from every node")
    for raw in commands:
        name = command(raw)
        trial = deepcopy(state)
        event = p.receipts(p.requirements.capture(deepcopy(raw), False), ())
        if event["op"] == "try":
            lesson = p.suggestion(trial, event["id"], event["method"])
            if lesson:
                event["lesson"] = lesson
        if event["op"] == "pass" and trial["items"]["ship"].get("lesson"):
            raw["applied"] = event["applied"] = "checked the actual release"
        try:
            p.apply_checked(trial, event)
            view = p.summary("graph", index, trial, detail=True)
        except p.Stop:
            yield name, raw, None, None
        else:
            yield name, raw, trial, observe(view)


def explore(p, ops):
    """Breadth-first representatives, not paths selected by the expected model."""
    seed = plan("ship", ship=dict(output="result"))
    start = p.start(p.requirements.capture(deepcopy(seed), True))
    first = observe(p.summary("graph", 1, start, detail=True))
    seen = {first[0]}
    queue = deque([(start, first, [])])
    with (
        TemporaryDirectory() as folder,
        patch.dict(os.environ, CODEX_HOME=str(Path(folder) / "user")),
    ):
        root = Path(folder) / "workspace"
        root.mkdir()
        while queue:
            state, (node, visible), path = queue.popleft()
            # Reopen each shortest witness from SQLite through the actual ledger.
            key = f"branch{len(seen)}x{len(queue)}"
            p.ledger(root, key, 0, deepcopy(seed))
            for i, event in enumerate(path, 1):
                p.ledger(root, key, i, deepcopy(event))
            restored = p.ledger(root, key)
            if observe(restored) != (node, visible):
                raise ValueError(f"persisted view differs after {path}")
            edges = []
            for name, raw, trial, after in successors(p, state, path, ops):
                target, view = after or (node, visible)
                if target not in seen:
                    seen.add(target)
                    queue.append((trial, after, [*path, raw]))
                edges.append(f"⟨.{name}, {boolean(after is not None)}, {target}, {view}⟩")
            yield node, visible, edges, tuple(command(e) for e in path), recommendation(restored)
