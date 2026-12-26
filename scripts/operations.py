"""One operation per attempt. Receipts outlive invalidation of the task they served."""

from enum import Enum

if __package__:
    from .verified_push import Stop
else:
    from verified_push import Stop


class Phase(Enum):
    idle = "idle"
    working = "working"
    reading = "reading"
    sending = "sending"
    unknown = "unknown"
    due = "due"
    verifying = "verifying"


class Signal(Enum):
    work = "work"
    read = "read"
    submit = "submit"
    verify = "verify"
    lost = "lost"
    done = "done"
    absent = "absent"
    accept = "accept"
    interim = "interim"
    sample = "sample"


def transition(phase, signal):
    """None rejects the event. The full product is checked against Operations.lean."""
    if phase == Phase.idle:
        return {
            Signal.work: Phase.working,
            Signal.read: Phase.reading,
            Signal.submit: Phase.sending,
        }.get(signal)
    if phase == Phase.due:
        return Phase.verifying if signal == Signal.verify else None
    if signal == Signal.lost:
        if phase == Phase.verifying:
            return Phase.due
        return Phase.idle if phase == Phase.reading else Phase.unknown
    if signal in (Signal.done, Signal.absent):
        if phase in (Phase.reading, Phase.verifying):
            return None
        return Phase.due if signal == Signal.done else Phase.idle
    if phase == Phase.unknown:
        return None
    if signal == Signal.accept:
        return Phase.idle
    if signal in (Signal.interim, Signal.sample) and phase != Phase.sending:
        if phase == Phase.verifying:
            return Phase.due if signal == Signal.interim else None
        return Phase.idle
    return None


def step(phase, signal):
    result = transition(phase, signal)
    if result is None:
        if phase == Phase.due:
            raise Stop("先独立回读原操作。try 加 verify:true，不能重发")
        if phase in (Phase.unknown, Phase.sending):
            raise Stop("请查原请求。progress 填 effect 为 done 或 absent，无法确认用 block")
        raise Stop("操作与当前回执不符。核对尝试、只读方式和实际版本")
    return result


def intent(row, event):
    if event.get("verify", False) is True:
        return Signal.verify
    # An output can be a local file as well as a result on a remote service.
    if "mode" not in event:
        return Signal.submit if row.get("output") == "result" else Signal.work
    mode = event["mode"]
    if mode not in ("read", "submit"):
        raise Stop("mode 只填 read（只读）或 submit（提交），普通工作省略")
    return Signal(mode)


def phase(row, attempt=None):
    attempt = attempt or row.get("pending")
    if attempt:
        if attempt.get("interrupted"):
            return Phase.unknown
        return step(Phase.due if attempt.get("verify") else Phase.idle, intent(row, attempt))
    return Phase.due if "verify_only" in row else Phase.idle


def begin(row, event, build, method):
    if type(event.get("verify", False)) is not bool or (event.get("verify") and "mode" in event):
        raise Stop("verify 只能用布尔值，回读时不再指定 mode")
    requested = intent(row, event)
    if requested == Signal.submit and not build:
        raise Stop("提交操作需要 build 标识实际版本")
    current = phase(row)
    previous = row.get("applied_builds", {}).get(build)
    if current == Phase.due:
        if build != row["verify_only"]:
            raise Stop("先核实原操作实际生效的版本，不能用新版本替代")
        previous = row["submitted_method"]
    elif previous is not None:
        current = Phase.due
    result = step(current, requested)
    if result == Phase.sending:
        row.pop("last_effect", None)
    if result == Phase.verifying:
        if previous == method:
            raise Stop("请用独立回读方法核实已有结果，不要重复原操作")
        row["verify_only"] = build
        row["submitted_method"] = previous
    return result


def interrupt(state, *, park):
    """A lost response and a cancelled prerequisite leave the same uncertainty."""
    attempt = state.get("attempt")
    if not attempt:
        return
    row = state["items"][attempt["id"]]
    target = step(phase(row, attempt), Signal.lost)
    state.pop("attempt")
    if target == Phase.unknown:
        pending = dict(attempt, interrupted=True)
        if park:
            row["pending"] = pending
        else:
            state["attempt"] = pending
    # A read cannot send an operation. Its receipt, if any, is still on the item.


def recover(state, *, include_withdrawn=False):
    if state.get("attempt"):
        return
    for row in state["items"].values():
        if "pending" not in row or row.get("state") == "block" or "receipt_block" in row:
            continue
        if row.get("state") == "withdraw" and not include_withdrawn:
            continue
        state["attempt"] = row.pop("pending")
        state.pop("review", None)
        return


def cancelled_pending(state):
    """Checking a prior effect never restores the withdrawn request."""
    active = (state.get("attempt") or {}).get("id")
    return [
        k
        for k, row in state["items"].items()
        if row.get("state") == "withdraw" and ("pending" in row or k == active)
    ]


def record_effect(row, build, method, effect, evidence):
    """One source for the last receipt and all versions known to have been submitted."""
    row["last_effect"] = dict(build=build, effect=effect, evidence=evidence)
    if build and effect == "done":
        row.setdefault("applied_builds", {})[build] = method


def result(row, attempt, event, build, method):
    """Confirming a previous effect and accepting a new deliverable are distinct."""
    if "effect" in event:
        if event["op"] != "progress" or event["effect"] not in ("done", "absent"):
            raise Stop("progress 的 effect 只接受 done 或 absent，无法确认用 block")
        signal = Signal(event["effect"])
    else:
        signal = {"pass": Signal.accept, "sample": Signal.sample}.get(event["op"], Signal.interim)
    current = phase(row, attempt)
    target = step(current, signal)
    if signal == Signal.absent:
        identity = [method, build, attempt.get("full", False)]
        if identity in row.get("tried", []):
            row["tried"].remove(identity)
    if target == Phase.due and signal == Signal.done:
        row["verify_only"] = build
        row["submitted_method"] = method
    if signal in (Signal.done, Signal.absent):
        record_effect(row, build, method, signal.value, event["evidence"])
    elif current == Phase.sending and signal == Signal.accept:
        record_effect(row, build, method, "done", event["evidence"])
    if signal == Signal.accept:
        row.pop("verify_only", None)
        row.pop("submitted_method", None)
    return target
