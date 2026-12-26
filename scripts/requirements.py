"""Trace original instructions to observations without retaining their text."""

import hashlib
import re
import unicodedata

if __package__:
    from .verified_push import Stop
else:
    from verified_push import Stop


# Boundaries are cues for review, not a language model or a classifier of intent.
_OLD_BOUNDARY = re.compile(
    r"[\r\n。？！；，、;!?]+|(?<!\d),(?!\d)|(?<!\d)\.(?=\s|$)|"
    r"\b(?:and|then|also)\b|并且|同时|以及|(?<!合)并(?!行|发|列|不|非|无|未|存|联|入|集)",
    re.IGNORECASE,
)


_BOUNDARY = re.compile(
    _OLD_BOUNDARY.pattern + r"|(?<![参给赋授赠提])与(?!其)|(?<![缓平调饱柔亲温])和(?!平|谐|睦)|"
    r"(?:之?后)(?=\s*(?:再|在|同时|也|将|把|更新|安装|启用|发布|同步|下载|部署|检查|验证))",
    re.IGNORECASE,
)


def parts(text, *, old=False):
    if not isinstance(text, str):
        raise Stop("请从原始委托提供 request 或 --request 文件，不能用待办清单代替")
    text = unicodedata.normalize("NFC", text.lstrip("\ufeff"))
    chunks = [" ".join(s.split()) for s in (_OLD_BOUNDARY if old else _BOUNDARY).split(text)]
    chunks = [s for s in chunks if s]
    if not chunks:
        raise Stop("没有可核对的原始要求")
    return chunks


def fingerprints(text, *, old=False):
    return [hashlib.sha256(s.encode("utf8")).hexdigest() for s in parts(text, old=old)]


def capture(event, initial):
    """Only the input boundary can create the ledger's source fingerprints."""
    if not isinstance(event, dict) or {"anchors", "prior", "schema"}.intersection(event):
        raise Stop("不能直接提交原文摘要或记录版本，请提供原始要求")
    op = event.get("op")
    if (
        initial
        or op in ("finish", "withdraw")
        or (op == "reopen" and "request" in event)
        or (op == "add" and event.get("origin") == "request")
        or (op == "add" and event.get("origin") == "gap" and "request" in event)
        or (op == "adopt" and "bindings" in event)
    ):
        event = dict(event)
        text = event.pop("request", None)
        event["anchors"] = fingerprints(text)
        if op == "adopt":
            event["prior"] = fingerprints(text, old=True)
    return event


def match(previous, current):
    """Return the new positions of original clauses, preserving order and duplicates."""
    remaining = iter(enumerate(current, 1))
    positions = {}
    for number, anchor in enumerate(previous, 1):
        for index, digest in remaining:
            if digest == anchor:
                positions[number] = index
                break
        else:
            raise Stop(f"原要求第 {number} 段缺失、改写或换序。请重读原件，保留后续补充和撤回")
    return positions


def obligations(items):
    return [key for key, row in items.items() if row["kind"] != "idea"]


def active(items):
    """Only a live obligation can carry impact, versions or a delivery."""
    return [key for key in obligations(items) if items[key].get("state") != "withdraw"]


def outputs(items):
    return [key for key in active(items) if items[key].get("output")]


def numbers(value, allowed, field):
    if (
        not isinstance(value, list)
        or not value
        or not all(type(n) is int and n in allowed for n in value)
        or len(value) != len(set(value))
    ):
        raise Stop(f"请给 {field} 提供范围内不重复的原文段号数组")
    return list(value)


def parts_for(value, allowed):
    return numbers([value] if type(value) is int else value, allowed, "part")


def initial(items, anchors, bindings=None):
    """Bind before observing outcomes. Extra clauses stay visible until a gap is filled."""
    keys = obligations(items)
    if bindings is None:
        return {key: [min(i, len(anchors))] for i, key in enumerate(keys, 1)}
    if not isinstance(bindings, dict) or set(bindings) != set(keys):
        raise Stop("bindings 须列出每个承诺的原文段号，不含可选想法")
    allowed = range(1, len(anchors) + 1)
    return {key: numbers(value, allowed, key) for key, value in bindings.items()}


def unbound(state):
    assigned = {n for numbers in state["bindings"].values() for n in numbers}
    return sorted(set(range(1, len(state["anchors"]) + 1)) - assigned)


def start_work(state, event):
    """A settled instruction cannot withdraw later work. Leave its unused parts open."""
    batch = state.get("change")
    if not batch:
        return
    interrupted = batch.get("interrupted", ())
    if any("pending" in state["items"][k] for k in interrupted):
        return
    if event.get("verify") and event["id"] in interrupted:
        return
    # Derive expiry from the chronology even when reading an earlier schema.
    # Old accepted events stay readable. New writes cannot inherit their permission.
    batch.setdefault("expired", set()).update(batch["used"])


def suspend_change(state):
    """Keep unassigned clauses while a receipt takes priority over a scope change."""
    batch = state.get("change")
    if not batch:
        return
    if batch.get("shared") or any(n >= batch["first"] for n in unbound(state)):
        batch["reserved"] = list(batch["used"])
    else:
        state.pop("change")


def change(state, e):
    """Assign the new obligation at the time of a scope change, never at finish."""
    key = e["id"]
    links = state["bindings"]
    current = state["anchors"]
    cancel = e["op"] == "withdraw"
    restore = e["op"] == "reopen"
    origin = e["op"] if cancel or restore else e["origin"]
    if origin == "bug":
        if "part" in e or "restates" in e:
            raise Stop("缺陷沿用所属承诺的原文段号")
        links[key] = [links[e["parent"]][0]]
        return
    supplied = e.get("part")
    incoming = e.get("anchors")
    if origin == "gap":
        if "restates" in e:
            raise Stop("补漏使用 part，只有用户变更能重申已有约定")
        if incoming:
            positions = match(current, incoming)
            for target, numbers in links.items():
                links[target] = [positions[n] for n in numbers]
            state["anchors"] = current = incoming
            state.pop("change", None)
        choices = unbound(state)
        if not choices and len(current) == 1:
            choices = [1]
        allowed = range(1, len(current) + 1)
    else:
        if not incoming:
            raise Stop("请提供本次范围变更的原文")
        # A single correction may cancel one item and introduce a replacement.
        previous = state.get("change")
        if previous and incoming in (previous["source"], current):
            batch = previous
            if incoming == current:
                batch["full"] = True
        else:
            full = incoming[: len(current)] == current
            delta = incoming[len(current) :] if full else incoming
            if not delta or not (full or any(d not in current for d in delta)):
                raise Stop("未找到新的变更依据，请提供本次补充或撤回的原文")
            batch = dict(source=delta, first=len(current) + 1, used=[], full=full)
            state["change"] = batch
            state["anchors"] = current = current + delta
        reserved = set(batch.get("reserved", ()))
        if "part" in e:
            reserved.difference_update(batch.get("shared", ()))
        if not (state.get("_v14") or state.get("_v15")):
            reserved.update(batch.get("expired", ()))
        allowed = [n for n in range(batch["first"], len(current) + 1) if n not in reserved]
        choices = [n for n in allowed if n not in batch["used"]]
        # A two-part replacement conventionally names the cancellation first.
        # Multiple changes in a different order can name their exact part explicitly.
        if not cancel and len(choices) == 2:
            choices.reverse()
    selected = parts_for(supplied if "part" in e else next(iter(choices), None), allowed)
    if origin != "gap":
        # Re-delivery of an old clause is not a new instruction. A new occurrence
        # in the full transcript may repeat an earlier request for the same action.
        def previous_words(owner):
            return state.setdefault("scope_words", {}).setdefault(
                owner,
                {
                    "withdraw": set(),
                    "reopen": {current[n - 1] for n in links[owner]},
                },
            )

        def remember(owner, role, values):
            known = previous_words(owner)[role]
            assign(values, known if batch["full"] else ())
            known.update(current[n - 1] for n in values)

        def assign(values, permitted=(), *, new_item=False):
            old = set(current[: batch["first"] - 1])
            words = {current[n - 1] for n in values}
            # A full transcript proves the occurrence is new, not which item it
            # describes. Tie a repeated condition to a new clause in this group.
            fresh_group = new_item and batch["full"] and bool(words - old)
            if not fresh_group and (words & old).difference(permitted):
                raise Stop("不能用旧要求充当新的变更依据，请核对 part 或附按时间追加的完整原文")
            batch["used"].extend(values)

        if cancel or restore:
            remember(key, origin, selected)
        else:
            assign(selected, new_item=True)
        # A single directive can affect several items. Settling an outstanding
        # request must not consume its wording. Only an explicit part can re-use it,
        # and the same item cannot claim that part twice. A new message closes it.
        interrupted = {k for k, row in state["items"].items() if "pending" in row}
        if state.get("attempt"):
            interrupted.add(state["attempt"]["id"])
        if interrupted:
            batch.setdefault("interrupted", set()).update(interrupted)
            batch.setdefault("shared", set()).update(selected)
        restates = e.get("restates", {})
        if not isinstance(restates, dict):
            raise Stop("restates 应是待验事项到本次重申段号的映射")
        for target, value in restates.items():
            extra = parts_for(value, allowed)
            if (
                target not in links
                or target == key
                or set(extra).intersection(batch["used"])
                or state["items"][target].get("state") in ("pass", "withdraw")
            ):
                raise Stop("重申只能指向待验事项和本次尚未分配的段号")
            # Reaffirming a still-active item carries that item's earlier positive
            # wording, never a cancellation or a different item's instruction.
            remember(target, "reopen", extra)
            links[target].extend(extra)
    if cancel or restore:
        if set(selected).intersection(links[key]):
            raise Stop("这段原文已经用于该项，撤回或恢复需要新的变更依据")
        links[key].extend(selected)
    else:
        links[key] = selected


def verify(items, anchors, audit, bindings=None):
    """Every clause and every agreed item needs an independently observed outcome."""
    if not anchors or not isinstance(audit, list):
        raise Stop("请对照原文逐段提交 audit。用 --scan 只看原要求")
    pairs = {(n, k) for k, ns in (bindings or {}).items() for n in ns}
    covered, checked, observations = set(), set(), set()
    for entry in audit:
        if not isinstance(entry, dict) or entry.keys() - {
            "part",
            "id",
            "status",
            "build",
            "seen",
            "shared",
        }:
            raise Stop("audit 每条需有 part、id、status、seen，已验版本另附 build")
        number, key = entry.get("part"), entry.get("id")
        if type(number) is not int or not 1 <= number <= len(anchors):
            raise Stop("part 须对应 --scan 给出的原文段号")
        row = items.get(key) if isinstance(key, str) else None
        if not row or row["kind"] == "idea":
            raise Stop(f"原文第 {number} 段尚无对应承诺。漏项先用 add 补回")
        if bindings is not None:
            if (number, key) not in pairs:
                raise Stop(
                    f"原文第 {number} 段未分配给 {key} 或重复核对。漏项用 add 补回，shared 不能改配"
                )
            pairs.remove((number, key))
        if "shared" in entry and not isinstance(entry["shared"], str):
            raise Stop("shared 需要文字说明")
        if key in checked:
            reason = entry.get("shared")
            if not isinstance(reason, str) or not reason.strip() or reason == entry.get("seen"):
                raise Stop(
                    f"{key} 已用于另一段。独立交付请用 add 补回，同一结果请用 shared 说明对应关系"
                )
        status = row.get("state")
        if status not in ("pass", "block", "withdraw"):
            status = "waiting"
        if entry.get("status") != status:
            raise Stop(f"{key} 的复核结论与实际进度不符。请先核实结果或重开失效项")
        expected = row.get("build") if status == "pass" else None
        if entry.get("build") != expected:
            raise Stop(f"{key} 的实际验收版本与复核不符。请检查交付入口和 build")
        seen = entry.get("seen")
        value = (
            re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", seen).casefold())
            if isinstance(seen, str)
            else ""
        )
        if (
            not value
            or value in observations
            or value in {"通过", "已完成", "已验证", "已检查", "ok", "pass"}
        ):
            raise Stop(f"原文第 {number} 段需有独立的实际观察，不能复用同一句结论")
        observations.add(value)
        covered.add(number)
        checked.add(key)
    missing = set(range(1, len(anchors) + 1)) - covered
    if missing:
        raise Stop(f"原文第 {min(missing)} 段没有验收依据。用 --scan 复查，漏项先用 add 补回")
    if pairs:
        number, key = min(pairs)
        raise Stop(f"缺少原文第 {number} 段对应 {key} 的实际观察")
    absent = set(obligations(items)) - checked
    if absent:
        raise Stop("以下承诺未与原要求和结果核对：" + "、".join(sorted(absent)))
