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
    "can_switch": "ready urgent explained",
    "defer": "stalled urgent",
    "scale": "full versioned sample_matches",
}
THEOREMS = (
    "noEarlyDelivery",
    "noWorkWhilePaused",
    "sameVersionRequired",
    "Histories.scopeOrder",
    "Histories.noSubstitute",
    "Histories.noRepeatUntilReceipt",
)
# Missing input families and silently reduced coverage cannot refresh the packaging record.
COVERAGE = {
    "view": 378,
    "trial": 64,
    "closing": 42,
    "scope": 18,
    "pending": 8,
    "copies": 4,
    "retry": 32,
    "late": 2,
}
INPUTS = (
    "scripts/policy.py",
    "scripts/requirements.py",
    "scripts/acceptance.py",
    "scripts/artifacts.py",
    "scripts/progress.py",
    "proofs/check.py",
    "proofs/Policy.lean",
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


def certificate(acceptance, progress):
    """Materialize complete finite graphs, then prove agreement by cases inside Lean."""
    from proofs.records import clauses

    policy = acceptance.policy
    source = "\n".join(
        (ROOT / "proofs" / name).read_text(encoding="utf-8")
        for name in ("Policy.lean", "Records.lean", "Histories.lean")
    )
    lines = [source, "namespace Doctor", "set_option maxHeartbeats 2000000"]
    count = 0
    public = {k for k, v in vars(policy).items() if not k.startswith("_") and callable(v)}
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
    for label, rows in clauses(acceptance, progress):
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
    return "\n".join(lines) + "\n", count, totals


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
            source, count, totals = certificate(acceptance, progress)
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
        sys.exit("Verification failed: " + ", ".join(absent[:5]) + "\n" + "\n".join(details)[:1500])
    if fingerprint() != before:
        sys.exit("Sources changed during verification. Re-run before packaging.")
    if args.record:
        RECORD.write_text(before + "\n", encoding="ascii")
    print(f"Lean verified {len(RULES)} rules on {count} inputs and {len(THEOREMS)} invariants.")
    print("Record comparisons: " + ", ".join(f"{k}={v}" for k, v in totals.items()))


if __name__ == "__main__":
    main()
