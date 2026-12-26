"""Finite, side-effect free decisions. proofs/check.py links these functions to Lean."""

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


def choose(*, paused, pending, ready, stalled, reviewed, unfinished):
    if paused:
        return "pause"
    if pending:
        return "inspect"
    if ready:
        return "change" if stalled else "work"
    if not reviewed:
        return "review"
    return "blocked" if unfinished else "deliver"


def permits(action, op):
    """Phase permission only. The caller checks the target, evidence and revision."""
    if op not in OPS:
        return False
    if action == "pause":
        return op == "resume"
    if op == "try":
        return action in ("work", "change")
    if op == "finish":
        return action == "review"
    if op in ("sample", "pass", "progress", "stalled"):
        return action == "inspect"
    if op in ("add", "first", "reopen", "detach"):
        return action != "inspect"
    return op in ("pause", "adopt", "withdraw", "block")


def compatible(*, passed, versioned, same, required):
    return passed and (same if versioned else not required)


def can_switch(*, ready, urgent, explained):
    return ready and not urgent and explained


def defer(*, stalled, urgent):
    return stalled and not urgent


def prior(*, due, required, versioned, conflict):
    """The original receipt may be valid while the current result is still missing."""
    return due and (conflict or (required and not versioned))


def scale(*, full, versioned, sample_matches):
    return not full or (versioned and sample_matches)
