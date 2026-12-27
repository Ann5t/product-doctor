"""Link finite Python decisions to their Lean contracts. Maintainers only."""

import argparse
import hashlib
import inspect
import itertools
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOOL = (False, True)
ACTIONS = ("pause", "inspect", "work", "change", "review", "blocked", "deliver")
OPS = (
    "pause",
    "resume",
    "try",
    "finish",
    "pass",
    "sample",
    "progress",
    "stalled",
    "adopt",
    "block",
    "withdraw",
    "add",
    "first",
    "reopen",
    "detach",
)
DOMAINS = {"Bool": BOOL, "Action": ACTIONS, "Op": OPS}
# Pin names as well as arity. A reordered Boolean parameter can change a theorem.
RULES = {
    "choose": "paused pending ready stalled reviewed unfinished",
    "permits": "action op",
    "compatible": "passed versioned same required",
    "can_switch": "ready reserved",
    "defer": "stalled urgent",
    "prior": "due required versioned conflict",
    "scale": "full versioned sample_matches",
}
THEOREMS = (
    "noEarlyDelivery",
    "noWorkWhilePaused",
    "sameVersionRequired",
    "Histories.scopeOrder",
    "Histories.noSubstitute",
    "Graph.noRepeatUntilReceipt",
    "Graph.noUnresolvedDelivery",
    "Operations.noResubmit",
    "Operations.readOnly",
    "Operations.checked",
    "Operations.canSample",
    "Continuity.unchangedByOther",
    "Continuity.cannotForgetSuccess",
    "Continuity.noThirdAttempt",
    "Continuity.oldCannotGovern",
    "Continuity.laterControls",
    "Continuity.repeatedOrder",
    "Continuity.bindingRole",
    "Continuity.retryOnce",
    "checked_reachability",
    "checked_progress",
    "Graph.commandCoverage",
)
# Missing input families and silently reduced coverage cannot refresh the packaging record.
COVERAGE = {
    "view": 378,
    "trial": 64,
    "closing": 42,
    "scope": 18,
    "pending": 16,
    "graph": 64,
    "impact": 24,
    "parts": 8,
    "versions": 8,
    "reports": 18,
    "promotions": 4,
    "batches": 8,
    "instructions": 8,
    "knownResults": 8,
    "knownPrerequisites": 16,
    "handoffs": 8,
    "parallelReceipts": 8,
    "revivals": 16,
    "replacements": 8,
    "refusals": 64,
    "samplePurpose": 8,
    "alignments": 8,
    "groupChanges": 8,
    "copyHistory": 32,
    "repeatedTerms": 8,
    "changeWindow": 8,
    "frontier": 165,
    "manifests": 32,
    "occurrences": 16,
    "intake": 16,
    "correspondence": 32,
    "messages": 16,
    "witnesses": 16,
    "propagation": 16,
    "pairedDeliveries": 32,
    "chronology": 16,
    "upgradeDecisions": 8,
    "firstFiles": 16,
    "boundaries": 16,
    "sources": 16,
    "distribution": 16,
    "gaps": 16,
    "routes": 16,
    "newOrders": 16,
    "filings": 16,
    "derivative": 32,
    "targets": 16,
    "jointOrders": 16,
    "variantSets": 32,
    "renewed": 16,
    "scopeBindings": 16,
    "regenerations": 16,
    "delayedChanges": 16,
    "coherent": 16,
    "reaffirmed": 16,
    "predecessors": 16,
    "additionalCopies": 16,
    "mixedOrders": 16,
    "sameRecipients": 16,
    "manyPlaces": 32,
    "repairNames": 32,
    "otherFiles": 16,
    "initialPlaces": 16,
    "sourceDeliveries": 32,
    "distinctVerbs": 16,
    "addedTerms": 16,
    "historicalFiles": 16,
    "sharedDirectives": 16,
    "copies": 4,
    "retry": 32,
    "late": 2,
}
INPUTS = (
    "scripts/policy.py",
    "scripts/operations.py",
    "scripts/requirements.py",
    "scripts/acceptance.py",
    "scripts/artifacts.py",
    "scripts/progress.py",
    "scripts/lessons.py",
    "scripts/history.py",
    "scripts/migration.py",
    "scripts/facts.py",
    "scripts/locations.py",
    "proofs/check.py",
    "proofs/Policy.lean",
    "proofs/Operations.lean",
    "proofs/Continuity.lean",
    "proofs/continuity.py",
    "proofs/Graph.lean",
    "proofs/graph.py",
    "proofs/changes.py",
    "proofs/contracts.py",
    "proofs/Records.lean",
    "proofs/records.py",
    "proofs/Histories.lean",
    "proofs/histories.py",
)
RECORD = ROOT / "proofs/checked.sha256"


def fingerprint(payload=None):
    """Source freshness only. This is neither a signature nor a proof of Python itself."""
    digest = hashlib.sha256()
    for name in INPUTS:
        if payload is not None and name.startswith("scripts/"):
            data = payload[name]
        else:
            data = (ROOT / name).read_bytes()
        digest.update(name.encode() + b"\0" + data.replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def require_current(payload):
    if not RECORD.is_file() or fingerprint(payload) != RECORD.read_text(encoding="ascii").strip():
        raise ValueError("打包内容或证明已变化，请先运行 python -B proofs/check.py --record 再打包")


def literal(kind, value):
    # Only render known constructors. No file paths, user data or expressions.
    if type(value) is not type(DOMAINS[kind][0]) or value not in DOMAINS[kind]:
        raise ValueError(f"invalid {kind} result: {value!r}")
    if kind == "Bool":
        return str(value).lower()
    return ".on" + value.capitalize() if kind == "Op" else "." + value


def check_projection(progress, answer, *, paused, pending, ready, stalled, reviewed, unfinished):
    """For each one-item projection, also ask the actual CLI summary for its answer."""
    if (ready and not unfinished) or ((stalled or pending) and not ready):
        return  # impossible for a single item; the pure rule still covers this tuple
    status = ("stalled" if stalled else "open") if ready else ("block" if unfinished else "pass")
    state = {
        "goal": "x",
        "brief": {"x": "x"},
        "items": {"x": {"kind": "must", "accept": "x", "state": status}},
        "attempt": {"id": "x"} if pending else None,
        "paused": paused,
        "review": reviewed,
    }
    view = progress.summary("check", 1, state)
    if view["action"] != answer:
        raise ValueError(f"CLI reported {view['action']} for {state}, rule returned {answer}")


def continuity_certificate(facts):
    """Both the actual reduction and the actual gate come from the shipped module."""
    rows = ["def step : Budget → Impact → Budget"]
    for budget, impact in itertools.product(facts.Budget, facts.Impact):
        answer = facts.accumulate(budget, impact)
        if type(answer) is not facts.Budget:
            raise ValueError("invalid budget transition")
        rows.append(f"  | .{budget.name}, .{impact.name} => .{answer.name}")
    rows.append("def allowed : Budget → Bool")
    for budget in facts.Budget:
        rows.append(f"  | .{budget.name} => {literal('Bool', facts.may_submit(budget))}")
    rows.append("def scopeStep : Bool → Bool → Directive → Option Bool")
    for old, earlier, directive in itertools.product(
        (False, True), (False, True), ("record", "withdraw", "restore", "link")
    ):
        answer = facts.scope_step(old, earlier, directive)
        value = "none" if answer is None else "some " + literal("Bool", answer)
        rows.append(
            f"  | {literal('Bool', old)}, {literal('Bool', earlier)}, .{directive} => {value}"
        )
    rows.append("def canRepeat : Origin → Bool → Bool → Bool → Bool")
    for origin in ("brief", "request", "gap", "bug", "idea"):
        for accepted, withdrawn, whole in itertools.product((False, True), repeat=3):
            actual = facts.permits_repeat(
                origin, accepted=accepted, withdrawn=withdrawn, whole=whole
            )
            inputs = ", ".join(literal("Bool", value) for value in (accepted, withdrawn, whole))
            rows.append(f"  | .{origin}, {inputs} => {literal('Bool', actual)}")
    rows.append("def claim : Direction → Bool → Role → Bool")
    for direction, owner, role in itertools.product(
        ("withdraw", "reopen", "restate"),
        (False, True),
        ("withdraw", "reopen", "add", "restate", "record"),
    ):
        answer = facts.requirements.coherent_claim(direction, owner, role)
        rows.append(
            f"  | .{direction}, {literal('Bool', owner)}, .{role} => {literal('Bool', answer)}"
        )
    return "\n".join(rows)


def operation_certificate(ops):
    """Use the exact finite Python function as data for every receipt theorem."""
    rows = ["def actual : Phase → Signal → Option Phase"]
    for phase, signal in itertools.product(ops.Phase, ops.Signal):
        result = ops.transition(phase, signal)
        if result is not None and not isinstance(result, ops.Phase):
            raise ValueError("invalid operation state")
        answer = f"some .{result.name}" if result else "none"
        rows.append(f"  | .{phase.name}, .{signal.name} => {answer}")
    return "\n".join(rows)


def graph_certificate(progress, lines):
    from proofs.graph import explore

    nodes, checks, choices = [], [], []
    witnesses, sizes = {}, set()
    for node, view, edges, path, proposal in explore(progress, OPS):
        choice = f"some .{proposal}" if proposal else "none"
        choices.append(f"({node}, {choice})")
        witnesses[f"checked_graph_{len(nodes)}"] = " -> ".join(("start", *path))
        sizes.add(len(edges))
        nodes.append(node)
        checks.append(f"Graph.check {node} {view} [" + ", ".join(edges) + "]")
    if len(sizes) != 1:
        raise ValueError("command coverage differs across graph states")
    if len(nodes) != len(set(nodes)):
        raise ValueError("duplicate graph states")
    lines.extend(
        [
            "def visited : List Graph.Node := [" + ", ".join(nodes) + "]",
            "theorem checked_reachability (m : Graph.Mark) (p : Graph.Place) (a r : Bool) :",
            "    visited.contains ⟨m, p, a, r⟩ = Graph.inScope ⟨m, p, a, r⟩ := by",
            "  cases m <;> cases p <;> cases a <;> cases r <;> rfl",
            "#print axioms checked_reachability",
            "def responses : List (Graph.Node × Option Graph.Input) := ["
            + ", ".join(choices)
            + "]",
            "def successfulResponse (s : Graph.Node) : Option Graph.Input :=",
            "    (responses.find? (fun x => x.1 == s)).bind (fun x => x.2)",
            "theorem checked_progress (m : Graph.Mark) (p : Graph.Place) (a r : Bool) :",
            "  (!Graph.inScope ⟨m,p,a,r⟩ || Graph.progresses ⟨m,p,a,r⟩ (successfulResponse ⟨m,p,a,r⟩)) = true := by",
            "  cases m <;> cases p <;> cases a <;> cases r <;> rfl",
            "#print axioms checked_progress",
        ]
    )
    return checks, witnesses, sizes.pop()


def certificate(acceptance, progress):
    """Materialize complete finite graphs, then prove agreement by cases inside Lean."""
    from proofs.records import clauses

    policy = acceptance.policy
    source = "\n".join(
        (ROOT / "proofs" / name).read_text(encoding="utf-8")
        for name in (
            "Policy.lean",
            "Operations.lean",
            "Continuity.lean",
            "Graph.lean",
            "Records.lean",
            "Histories.lean",
        )
    )
    marker = "-- @production-transition"
    if source.count(marker) != 1:
        raise ValueError("missing production transition table")
    source = source.replace(marker, operation_certificate(acceptance.operations))
    marker = "-- @production-budget"
    if source.count(marker) != 1:
        raise ValueError("missing production budget table")
    source = source.replace(marker, continuity_certificate(acceptance.facts))
    lines = [source, "namespace Doctor", "set_option maxHeartbeats 2000000"]
    count = 0
    public = {k for k, v in vars(policy).items() if not k.startswith("_") and callable(v)}
    if tuple(policy.OPS) != OPS:
        raise ValueError("command coverage changed: update Lean and the graph inputs")
    if public != RULES.keys():
        raise ValueError("every public decision needs a contract")
    for name, signature in RULES.items():
        fn = getattr(policy, name)
        names = signature.split()
        types = ("Action", "Op") if name == "permits" else ("Bool",) * len(names)
        result = "Action" if name == "choose" else "Bool"
        if list(inspect.signature(fn).parameters) != names:
            raise ValueError(f"update the contract for {name}")
        lines.append("def actual_" + name + " : " + " → ".join((*types, result)))
        for row in itertools.product(*(DOMAINS[t] for t in types)):
            inputs = ", ".join(literal(t, v) for t, v in zip(types, row))
            arguments = dict(zip(names, row))
            answer = fn(**arguments)
            output = literal(result, answer)
            if name == "choose":
                check_projection(progress, answer, **arguments)
            lines.append(f"  | {inputs} => {output}")
            count += 1
        xs = [f"x{i}" for i in range(len(types))]
        binders = " ".join(f"({x} : {t})" for x, t in zip(xs, types))
        args = " ".join(xs)
        law = name.split("_")[0] + "".join(p.capitalize() for p in name.split("_")[1:]) + "Law"
        cases = " <;> ".join("cases " + x for x in xs)
        lines.extend(
            [
                f"theorem checked_{name} {binders} :",
                f"    {law} {args} (actual_{name} {args}) = true := by",
                f"  {cases} <;> rfl",
                f"#print axioms checked_{name}",
            ]
        )

    totals = {}
    graph, witnesses, width = graph_certificate(progress, lines)
    for label, rows in itertools.chain(clauses(acceptance, progress), [("graph", graph)]):
        if label in totals or len(set(rows)) != len(rows):
            raise ValueError(f"duplicate comparisons in {label}")
        totals[label] = len(rows)
        for i, clause in enumerate(rows):
            name = f"checked_{label}_{i}"
            lines.append(f"theorem {name} : {clause} = true := by rfl")
            lines.append(f"#print axioms {name}")
    if totals != COVERAGE:
        raise ValueError(f"comparison coverage changed: {totals}")
    lines.append("end Doctor")
    return "\n".join(lines) + "\n", count, totals, witnesses, width


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lean", default="lean", help="Lean 4 executable")
    parser.add_argument(
        "--record", action="store_true", help="refresh the packaging check after verification"
    )
    args = parser.parse_args()
    before = fingerprint()
    sys.path.insert(0, str(ROOT))
    # Use the production import, with an empty cache so stale bytecode cannot supply answers.
    sys.dont_write_bytecode = True
    with tempfile.TemporaryDirectory() as fresh:
        sys.pycache_prefix = fresh
        from scripts import acceptance, progress

        policy = acceptance.policy
        if (
            Path(policy.__file__).resolve() != ROOT / "scripts/policy.py"
            or progress.decision is not acceptance.decision
        ):
            sys.exit("unexpected decision module")
        try:
            source, count, totals, witnesses, width = certificate(acceptance, progress)
        except (ValueError, acceptance.Stop) as exc:
            sys.exit(f"Decision wiring failed: {exc}")
    try:
        result = subprocess.run(
            [args.lean, "-DwarningAsError=true", "--stdin"],
            cwd=ROOT / "proofs",
            input=source,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"Lean did not run: {exc}")
    output = result.stdout + result.stderr
    expected = [*THEOREMS, *("checked_" + k for k in RULES)]
    for label in COVERAGE:
        expected.extend(f"checked_{label}_{i}" for i in range(totals[label]))
    confirmed = set(output.splitlines())
    absent = [
        name
        for name in expected
        if f"'Doctor.{name}' does not depend on any axioms" not in confirmed
    ]
    if result.returncode or absent:
        details = [
            line for line in output.splitlines() if "does not depend on any axioms" not in line
        ]
        first = next((witnesses[k] for k in absent if k in witnesses), None)
        hint = f"\nFirst failing release state via {first}" if first else ""
        sys.exit(
            "Verification failed: "
            + ", ".join(absent[:5])
            + hint
            + "\n"
            + "\n".join(details)[:1500]
        )
    if fingerprint() != before:
        sys.exit("Sources changed during verification. Re-run before packaging.")
    if args.record:
        RECORD.write_text(before + "\n", encoding="ascii")
    print(f"Lean verified {len(RULES)} rules on {count} inputs and {len(THEOREMS)} named checks.")
    print(
        f"Receipts: {len(acceptance.operations.Phase)} states x {len(acceptance.operations.Signal)} signals."
    )
    print(f"Reachable release graph: {totals['graph']} states x {width} inputs.")
    print("Record comparisons: " + ", ".join(f"{k}={v}" for k, v in totals.items()))


if __name__ == "__main__":
    main()
