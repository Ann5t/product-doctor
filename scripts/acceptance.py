"""Decide from registered obligations. Never run project operations here."""

import re
import unicodedata
from copy import deepcopy

if __package__:
    from . import artifacts, facts, operations, policy, requirements
    from . import verified_push as vcs
else:
    import artifacts
    import facts
    import operations
    import policy
    import requirements
    import verified_push as vcs

ORDER = ("risk", "core", "must", "idea")
Stop = vcs.Stop


def require(ok, message):
    if not ok:
        raise Stop(message)


def token(s):
    require(
        isinstance(s, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", s),
        "标识只用字母、数字、短横线和下划线，以字母或数字开头，最长 64 字符",
    )
    return s


def words(s):
    require(isinstance(s, str) and s.strip(), "请提供非空文字作为依据")
    return " ".join(s.split()).casefold()


def fields(data, required, optional=""):
    require(isinstance(data, dict), "需要 JSON 对象")
    missing = set(required.split()) - data.keys()
    require(not missing, "缺少字段 " + " ".join(sorted(missing)))
    require(data.keys() <= set((required + " " + optional).split()), "存在不支持的字段，请核对参数")


def signature(value, *, legacy=False):
    """Ignore presentation changes. Version identifiers remain case sensitive."""
    normalized = unicodedata.normalize("NFKC", words(value))
    result = "".join(c for c in normalized if c.isalnum() or c in "+-#")
    require(result or legacy, "请描述实际方法、依据或判断，不能只写标点")
    return result


def edges(row):
    return row.get("needs", []) + row.get("after", [])


def validate_item(item):
    fields(item, "kind accept", "needs after output expected_files expected_variants line")
    if "line" in item:
        require(item.get("output"), "line 只标在交付项上")
        token(item["line"])
    words(item["accept"])
    require(item["kind"] in ORDER, "kind 选 risk、core、must 或 idea")
    require(item.get("output") in (None, "file", "result"), "output 选 file 或 result")
    if "expected_files" in item:
        require(item.get("output"), "约定交付文件时请声明 output 为 file 或 result")
        expected = item["expected_files"]
        require(
            (type(expected) is int and expected > 0)
            or (
                isinstance(expected, list)
                and expected
                and all(
                    isinstance(name, str)
                    and name.strip()
                    and name not in (".", "..")
                    and not any(char in name for char in "/\\:\0")
                    for name in expected
                )
            ),
            "expected_files 请填正整数或文件名列表，不带目录",
        )
    if "expected_variants" in item:
        variants = item["expected_variants"]
        names = item.get("expected_files")
        require(
            isinstance(names, list) and isinstance(variants, dict) and variants
            and all(type(n) is int and 1 <= n <= names.count(name) for name, n in variants.items()),
            "expected_variants 按文件名填写不同内容的最低种数，不能超过 expected_files 中约定的份数",
        )
    require(all(isinstance(item.get(k, []), list) for k in ("needs", "after")), "依赖应为数组")
    require(len({token(v) for v in edges(item)}) == len(edges(item)), "依赖标识不能重复")


def order(items, first=None, *, live=None):
    """A prerequisite inherits the urgency of what it unlocks. Never promote an idea."""
    result, visiting = [], set()

    def visit(key):
        if live is not None and key not in live:
            return
        require(key in items and items[key]["kind"] != "idea", "不能依赖缺失项或可选想法")
        require(key not in visiting, "事项循环依赖")
        if key in result:
            return
        visiting.add(key)
        for parent in edges(items[key]):
            visit(parent)
        visiting.remove(key)
        result.append(key)

    for key in sorted(items, key=lambda k: (k != first, ORDER.index(items[k]["kind"]))):
        if items[key]["kind"] != "idea":
            visit(key)
    return result


def start(plan, *, legacy=False, replay=False, tracked=True):
    require(isinstance(plan, dict), "需要 JSON 对象")
    plan = deepcopy(plan)
    literal = tuple(plan.pop("literal", ()))
    fields(plan, "goal source" if legacy else "goal source brief", "items anchors bindings")
    words(plan["goal"])
    words(plan["source"])
    items = plan.get("items", {})
    require(isinstance(items, dict), "items 应是标识到选项的映射")
    if not legacy:
        brief = plan["brief"]
        require(isinstance(brief, dict) and brief, "先从原始委托提取 brief，不从进度表倒推")
        # The independent intake defines the obligations, even if planning skips one.
        planned = {}
        for key, accept in brief.items():
            options = items.get(key, {})
            require(
                isinstance(options, dict)
                and options.get("kind") != "idea"
                and options.get("accept", accept) == accept,
                "不能改写或降级原始约定",
            )
            planned[key] = {"kind": "must", **options, "accept": accept}
        for key, opts in items.items():
            if key not in planned:
                require(
                    isinstance(opts, dict) and opts.get("kind") == "idea",
                    "原始清单外的工作单独说明来源，用 add 登记",
                )
                planned[key] = opts
        items = planned
    require(items, "请列出原约定及验收条件")
    for key, item in items.items():
        token(key)
        validate_item(item)
        if not tracked and item.get("after"):
            item["_legacy_line"] = True
    order(items)
    state = dict(plan, items=items)
    if replay:
        state["prior_record"] = True
    if not replay and "anchors" in plan:
        if tracked and len(plan["anchors"]) > 1 and plan.get("bindings") is None:
            require(len(requirements.obligations(items)) <= len(plan["anchors"]),
                    "多段原文中有一段对应多项，请用 bindings 明确每项的段号")
        state["bindings"] = requirements.initial(items, plan["anchors"], plan.get("bindings"))
    if tracked and "anchors" in plan:
        agreement = facts.Agreement.read(state)
        agreement.distinct()
        state["_facts"] = facts.Facts(agreement, literal=literal)
    return state


def live_routes(items, ordered):
    """Project the validated DAG onto work that can still reach its goal.

    No urgency flows from a completed, retired or blocked goal. A hard input
    must be achievable, while a retired ordering constraint is already settled.
    """
    live = set()
    for k in ordered:
        row = items[k]
        if operations.blocked(row):
            continue
        if all(d in live or items[d].get("state") == "pass" for d in row.get("needs", ())) and all(
            d in live or items[d].get("state") in ("pass", "withdraw") for d in row.get("after", ())
        ):
            live.add(k)
    return live


def protected(items, first, live=None, *, include_risk=True):
    """A risk influences advice. Only an explicit user priority can restrict choice."""
    pending = [k for k, v in items.items() if k == first or (include_risk and v["kind"] == "risk")]
    result = set()
    while pending:
        key = pending.pop()
        if (
            key not in result
            and (live is None or key in live)
            and items[key].get("state") not in ("withdraw", "pass")
            and not operations.blocked(items[key])
        ):
            result.add(key)
            pending.extend(edges(items[key]))
    return result


def candidates(state):
    items, first = state["items"], state.get("first")
    remaining = [
        k for k in order(items, first) if items[k].get("state") not in ("pass", "withdraw")
    ]
    # Old journal entries were authorized with the original traversal. Replay
    # those decisions as recorded, then recompute the live graph at handoff.
    live = None
    if "_facts" in state or "_schema" not in state:
        live = live_routes(items, remaining)
        remaining = order(items, first, live=live) + [k for k in remaining if k not in live]
    # A cancelled prerequisite cannot stand in for a verified one. "after" is order only.
    ready = [
        k
        for k in remaining
        if not operations.blocked(items[k])
        and not set(edges(items[k])).intersection(remaining)
        and all(items[d].get("state") == "pass" for d in items[k].get("needs", []))
    ]
    urgent = protected(items, first, live)
    ready.sort(
        key=lambda k: (
            live is not None and k not in urgent,
            policy.defer(stalled=items[k].get("state") == "stalled", urgent=k in urgent),
        )
    )
    return remaining, ready, live


def available(state, ready, live):
    first = state.get("first")
    if not first:
        return ready
    items = state["items"]
    priority = protected(items, first, live, include_risk=False)
    return [k for k in ready if policy.can_switch(ready=True, reserved=bool(priority) and k not in priority)]


def decision(state):
    items = state["items"]
    remaining, ready, live = candidates(state)
    if not state.get("_v14") and not state.get("prior_record"):
        remaining.extend(operations.cancelled_pending(state))
    attempt = state.get("attempt")
    choices = available(state, ready, live)
    selected = attempt["id"] if attempt else next(iter(choices), None)
    action = policy.choose(
        paused=bool(state.get("paused")),
        pending=bool(attempt),
        ready=bool(ready),
        stalled=bool(selected and items[selected].get("state") == "stalled"),
        reviewed=bool(state.get("review")) and not historical_verdict(state),
        unfinished=bool(remaining),
    )
    if action == "pause":
        selected = None
    reason = {
        "pause": "本次已暂停，不开始新操作",
        "inspect": "已有尝试，先查实际结果，不能直接重做",
        "change": "上次没有新证据。核实阻碍后判断是否重试、换方法或先做其他事项",
        "review": "用 --scan 重读原要求和补充，逐段核实交付，漏项先补回",
        "deliver": "上次验收已核对全部承诺。此后如有变化，请重开受影响的事项复验",
        "blocked": "尚有受阻项，保留恢复条件并交付能用的部分",
    }
    if action == "review" and historical_verdict(state):
        reason[action] = "仅有旧版复核记录。接续同一委托时核对原件并重新验收，勿自动重做"
    if action == "inspect" and attempt.get("interrupted"):
        reason["inspect"] = (
            "原请求结果未确认。先回读。用 progress 和 effect 记录 done（已生效）"
            "或 absent（确定未生效）。无法判断用 block，不能重发"
        )
        if items[selected].get("state") == "withdraw":
            reason["inspect"] = (
                "事项已撤回。只查先前操作是否生效，不恢复任务。用 progress 和 effect 记录 done 或 absent，无法确认用 block"
            )
    if action == "work":
        reason[action] = "现在交付会缺少 " + items[selected]["accept"]
    return dict(
        action=action,
        reason=reason[action],
        next=selected,
        complete=action == "deliver",
        available=choices if action in ("work", "change") else [],
        alternative=(
            next((k for k in choices if k != selected), None)
            if action in ("work", "change")
            else None
        ),
        remaining=remaining,
        blocked=[
            k
            for k in remaining
            if operations.blocked(items[k])
            or any(items[d].get("state") == "withdraw" for d in items[k].get("needs", []))
        ],
        ideas=[k for k in items if items[k]["kind"] == "idea"],
    )


def local_rebuild(state, key, build):
    return (
        "_facts" in state
        and state["items"][key].get("output") != "result"
        and state["_facts"].local_rebuild(key, build)
    )


def _next_step(state, key):
    """Resolve the next admissible operation. Never manufacture a target version."""
    items = state["items"]
    row = items[key]
    target = artifacts.Target.for_item(items, key)
    step = dict(op="try", id=key)
    if "verify_only" in row:
        saved = row["verify_only"]
        if saved:
            step["build"] = saved
        step["verify"] = True
        reason = "原操作已经生效。用 verify:true 独立回读，不能重发"
        reason += "。原操作未标版本，此次省略 build" if not saved else "。用原版本 " + saved
        if target.prior(row):
            reason += "。只结清旧请求，当前目标仍需单独验收"
        elif local_rebuild(state, key, saved):
            reason = "已确认本地操作执行过。可回读，或省略 verify 重新执行本地操作，不能改成外部提交"
        return step, reason, False
    missing = requirements.unbound(state)
    if missing:
        if requirements.pending_message(state, missing[0]):
            return (
                dict(part=missing[0]),
                f"第 {missing[0]} 段尚未确定用途。先读原话，核实它对应的事项和动作，再逐项登记",
                False,
            )
        return (
            dict(op="add", origin="gap", part=missing[0]),
            f"原文第 {missing[0]} 段尚未登记。先核对并补齐，不能提交",
            False,
        )
    version = artifacts.shared_build(items, key) if target.required else None
    if target.sources:
        version = version or target.sources[0][1]
        other = target.conflict(version)
        if other:
            return (
                dict(op="reopen", id=other),
                f"版本不一致。已有验收版本 {version}，请核实实际目标后重开不符项，不要重发",
                False,
            )
    if version:
        step["build"] = version
        if operations.known(row, version) and not local_rebuild(state, key, version):
            step["verify"] = True
            return step, "该版本已有结果。只读核实，不要再次提交", False
    if (
        "_facts" in state
        and row.get("output") == "result"
        and state["_facts"].agreement.aliases(key)
    ):
        step["mode"] = "read"
        return step, "同一原文和结果存在多个编号，请只读核实原操作，不能重新提交", target.required
    reason = "现在交付会缺少 " + row["accept"]
    if row.get("state") == "stalled":
        reason = "上次没有新证据。核实阻碍后判断是否重试、换方法或先做其他事项"
    elif "verified_prior" in row:
        reason = "旧请求已核实。当前目标仍待交付，请核对本次 build"
    if row.get("applied_builds") or row.get("observed_builds"):
        reason += "。同版提交已有结果时用 verify:true 回读"
    return step, reason, target.required


def preview(state, view):
    """Exercise the public write gate in memory. No project operations, evidence or writes."""
    if view["action"] not in ("work", "change") or "bindings" not in state:
        return
    key = view["next"]
    row = state["items"][key]
    step, reason, needs_build = _next_step(state, key)
    if "op" not in step:
        view["reason"] = reason
        return  # The original needs an interpretation, not a guessed write.
    probe = dict(step)
    if step["op"] == "try":
        if needs_build and "build" not in probe:
            candidate = "preview"
            while operations.known(row, candidate):
                candidate += "_"
            probe["build"] = candidate
        method = "preview"
        if probe.get("verify"):
            prior = row.get("submitted_method") or row.get("observed_builds", {}).get(probe.get("build"))
            if method == prior:
                method = "readback"
        probe.update(method=method)
    elif step["op"] == "add":
        n = 1
        while f"gap{n}" in state["items"]:
            n += 1
        probe.update(
            id=f"gap{n}",
            source="preview",
            item=dict(accept="review original clause"),
            affects=[],
            reason="preview only",
        )
    else:
        probe["evidence"] = "preview change"
        if "part" in probe:
            probe["anchors"] = state["anchors"]
    try:
        apply_checked(state.copy() if "_facts" in state else deepcopy(state), probe)
    except Stop as exc:
        if "part" in step and step["op"] in ("withdraw", "reopen", "add"):
            view["reason"] = f"第 {step['part']} 段需要对照原文确认，尚未执行。{exc}"
            return
        raise Stop(f"无法登记建议步骤 {key}。进度未改变，请核对规则。{exc}") from exc
    view.update(next_step=step, reason=reason)
    if step.get("verify") and not artifacts.Target.for_item(state["items"], key).prior(row):
        if local_rebuild(state, key, step.get("build")):
            view.pop("verify_only", None)
            view["local_retry"] = True
    if needs_build:
        view["build_required"] = True


def add(state, event, historical):
    fields(event, "op id item origin source", "parent affects reason")
    items, key, item = state["items"], token(event["id"]), event["item"]
    require(key not in items, "标识已存在，不能覆盖原承诺")
    words(event["source"])
    origin = event["origin"]
    if isinstance(item, dict):
        item = {"kind": "idea" if origin == "idea" else "must", **item}
    validate_item(item)
    require(origin in ("request", "gap", "bug", "idea"), "请区分新约定、漏项、缺陷和想法")
    require((origin == "idea") == (item["kind"] == "idea"), "想法不得自动升级为承诺")
    require((origin == "bug") == ("parent" in event), "仅缺陷需指定 parent")
    require(
        origin in ("gap", "request") or not {"affects", "reason"}.intersection(event),
        "仅新增承诺或找回漏项时指定影响范围",
    )
    if origin == "bug":
        parent = token(event.get("parent"))
        require(
            parent in items
            and items[parent]["kind"] != "idea"
            and items[parent].get("state") != "withdraw",
            "缺陷应关联到受影响的承诺",
        )
        # Reporting a regression does not by itself establish a new build.
        invalidate(items, parent, event["source"], keep_trials=True)
        items[parent].setdefault("needs", []).append(key)
    elif origin != "idea" and not historical:
        outputs = requirements.outputs(items)
        if state.get("_v14"):
            outputs += [k for k, v in items.items() if v["kind"] == "idea" and v.get("output")]
        if "affects" in event or "reason" in event:
            words(event.get("reason"))
            outputs = event.get("affects")
            require(
                isinstance(outputs, list)
                and all(
                    token(k) in items
                    and items[k]["kind"] != "idea"
                    and items[k].get("state") != "withdraw"
                    for k in outputs
                )
                and len(set(outputs)) == len(outputs),
                "affects 只能列受影响的有效事项",
            )
        elif not outputs:
            require(
                not any(
                    items[k].get("state") == "pass" or "sample" in items[k]
                    for k in requirements.active(items)
                ),
                "已验工作未标出交付物，请用 affects 和 reason 明确哪些结论需重验",
            )
        for target in outputs:
            invalidate(items, target, event["source"])
            items[target].setdefault("needs", []).append(key)
    items[key] = dict(item, origin=origin, source=event["source"])
    if "_schema" in state and "_facts" not in state and item.get("after"):
        items[key]["_legacy_line"] = True
    if origin == "bug":
        items[key]["parent"] = parent
    order(items)


def invalidate(items, key, evidence, *, explicit=False, keep_trials=False, resume_receipt=False):
    """Invalidate accepted results, never erase an unrelated environmental blocker."""
    pending = [key]
    seen = set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        row = items[current]
        sleeping = "auto" in row and not (explicit and current == key)
        if sleeping and row["auto"][0] != "block":
            row["auto"] = ("open", evidence)
        if not (resume_receipt and current == key):
            operations.set_sample(row)
        if row.get("state") not in ("block", "withdraw") or (explicit and current == key):
            for name in (
                "resume",
                "build",
                "files",
                "derived",
                "applied",
                "skip",
                "lesson",
                "auto",
            ):
                row.pop(name, None)
            if not keep_trials:
                row.pop("observed", None)
            row.update(state="open", evidence=evidence)
        pending.extend(k for k, v in items.items() if current in v.get("needs", []))


def change_scope(state, key, proof, withdraw):
    items = state["items"]
    row = items[key]
    if (
        "_facts" not in state
        and not withdraw
        and row.get("state") == "block"
        and "pending" not in row
    ):
        # Pre-17 records stored the retry budget in a disposable task row.
        row.pop("misses", None)
    receipt = not withdraw and row.get("state") == "block" and "pending" in row
    invalidate(items, key, proof, explicit=True, resume_receipt=receipt)
    if withdraw:
        items[key]["state"] = "withdraw"


def prior_defects(state, proof):
    """Replay pre-0.14 decisions without reinterpreting a later recorded operation."""
    items = state["items"]
    changed = True
    while changed:
        changed = False
        for k, row in items.items():
            if row.get("origin") != "bug":
                continue
            active = any(
                k in other.get("needs", []) and other.get("state") != "withdraw"
                for other in items.values()
            )
            if not active and row.get("state") != "withdraw":
                row["auto"] = (row.get("state", "open"), row.get("evidence"))
                row.update(state="withdraw", evidence="关联事项均已撤回")
                if state.get("first") == k:
                    state.pop("first")
                changed = True
            elif active and row.get("auto"):
                row["state"], row["evidence"] = row.pop("auto")
                if row["state"] != "block":
                    invalidate(items, k, proof, explicit=True)
                changed = True


def required_defects(items):
    """Only live commitments can keep repairs alive. Explicit cancellations are barriers."""
    pending = [k for k in requirements.active(items) if items[k].get("origin") != "bug"]
    live = set()
    while pending:
        key = pending.pop()
        row = items[key]
        if key in live or (row.get("state") == "withdraw" and "auto" not in row):
            continue
        live.add(key)
        pending.extend(row.get("needs", []))
    return {key for key in live if items[key].get("origin") == "bug"}


def reconcile_defects(state):
    items = state["items"]
    required = required_defects(items)
    for key, row in items.items():
        if row.get("origin") != "bug":
            continue
        if key not in required and row.get("state") != "withdraw":
            if not (state.get("_v15") or state.get("_v14")):
                operations.park_block(row)
            row["auto"] = (row.get("state", "open"), row.get("evidence"))
            row.update(state="withdraw", evidence="关联事项均已撤回")
            if state.get("first") == key:
                state.pop("first")
        elif key in required and "auto" in row:
            row["state"], row["evidence"] = row.pop("auto")
            if not (state.get("_v15") or state.get("_v14")):
                operations.restore_block(row)
            if row["state"] == "open":
                invalidate(items, key, row["evidence"])


def recheck_inputs(items):
    # A new delivery can make a formerly unversioned prerequisite material.
    for key in artifacts.versioned(items):
        if items[key].get("state") == "pass" and not items[key].get("build"):
            invalidate(items, key, "新增交付依赖此项，请按实际构建重新核实")


def protect_attempt(state, *, replay):
    """Invalidating a prerequisite cannot undo a request that may have reached its target."""
    attempt = state.get("attempt")
    if not attempt:
        return
    items = state["items"]
    row = items[attempt["id"]]
    cancelled = row.get("state") == "withdraw"
    changed = any(items[k].get("state") != "pass" for k in row.get("needs", []))
    if not (cancelled or changed):
        return
    if not replay and not state.get("_v14"):
        operations.interrupt(state, park=cancelled)
        return
    original = dict(attempt, interrupted=True)
    if cancelled or replay:
        row["pending"] = original
        state.pop("attempt")
    else:
        state["attempt"] = original


def recover_attempt(state):
    # Earlier ledgers could complete with an unconfirmed, withdrawn operation.
    # Preserve recorded steps and surface that obligation at the upgrade boundary.
    current = not state.get("_v14") and not state.get("prior_record")
    include = current and bool(operations.cancelled_pending(state)) and not candidates(state)[1]
    operations.recover(state, include_withdrawn=include)


def historical_verdict(state):
    return "bindings" not in state and isinstance(state.get("review"), (str, list))


def identify(state, attempt):
    key = attempt["id"]
    return facts.Attempt(
        key,
        signature(attempt["method"], legacy=True),
        version(attempt),
        attempt.get("full", False),
        operations.intent(state["items"][key], attempt).value,
    )


def begin(state, e, pick, historical, *, replay=False):
    fields(e, "op id method", "why yes no build full instead lesson change verify mode")
    key = token(e["id"])
    if not historical:
        require(key in pick["available"], "该项受阻、依赖未满足或用户已指定优先事项")
    item = state["items"][key]
    for name in ("why", "instead", "change", "yes", "no"):
        if name in e:
            words(e[name])
    if "yes" in e and "no" in e:
        require(historical or signature(e["yes"]) != signature(e["no"]),
                "两个后续动作相同。无需分支时可省略 yes 和 no")
    full = e.get("full", False)
    require(type(full) is bool, "full 只能是布尔值")
    build = version(e)
    method = signature(e["method"], legacy=historical)
    target = artifacts.Target.for_item(state["items"], key)
    prior = not replay and not state.get("_v14") and target.prior(item)
    if replay:
        item.pop("pending", None)
    elif state.get("_v14"):
        require(e.get("verify", False) is ("verify_only" in item), "旧记录与回执不符")
        if "verify_only" in item:
            require(build == item["verify_only"], "先核实原操作实际生效的版本")
            require(method != item.get("submitted_method"), "请用独立回读方法核实已有结果")
    else:
        if not state.get("_v15") and "bindings" in state:
            require(
                operations.intent(item, e) != operations.Signal.submit
                or not requirements.unbound(state),
                "原文仍有未登记的条件。先用 add 补齐，期间只核实已有结果，不提交",
            )
        if "_facts" in state:
            state["_facts"].authorize(identify(state, e))
        operations.begin(
            item,
            e,
            build,
            method,
            legacy=state.get("_v15", False),
            local_rebuild=not prior and local_rebuild(state, key, build),
        )

    if not historical and not prior:
        if replay:
            required = target.required
            require(not required or build, "交付物和对应的验收项需用 build 标明实际版本")
            require(
                not incompatible(state["items"], item, build, required=required),
                "旧记录的前置版本不符",
            )
        else:
            target.check(build)
    # Size is a property of the operation itself, even when it only clears an old receipt.
    if not historical and not (state.get("_v15") and prior):
        legacy = replay or state.get("_v14") or state.get("_v15")
        same_purpose = item.get("sample_verify", False) == e.get("verify", False)
        require(
            policy.scale(
                full=full,
                versioned=bool(build),
                sample_matches=item.get("sample") == build and (same_purpose or bool(legacy)),
            ),
            "先用同版代表样本验证，再扩大投入。独立回读时样本和全量都要加 verify:true",
        )
    # A method label cannot tell us whether an ordinary retry will be useful.
    # Submission receipts were checked above, independently of this label.
    if "lesson" in e:
        item["lesson"] = e["lesson"]
    state["attempt"] = e


def version(e):
    if "build" in e:
        words(e["build"])
        return e["build"].strip()
    return None


def compatible(parent, build, required):
    expected = parent.get("build")
    return policy.compatible(
        passed=parent.get("state") == "pass",
        versioned=bool(expected),
        same=expected == build,
        required=required,
    )


def incompatible(items, row, build, *, strict=False, required=False):
    needs = row.get("needs", [])
    parents = artifacts.upstream(items, needs) if strict else needs
    return any(not compatible(items[key], build, required) for key in parents)


def resolving(state, event):
    if event.get("op") in ("progress", "sample", "pass", "stalled"):
        attempt = operations.parked_receipt(state, event) or state.get("attempt")
        if attempt:
            return identify(state, attempt)


def apply_checked(state, event):
    """New writes and replay commit the same transition, or leave the input untouched."""
    require(isinstance(event, dict) and isinstance(event.get("op"), str), "缺少 op 操作")
    book = state.get("_facts")
    if book is None:
        return transition(state, event)
    trial = deepcopy(state)
    for decision_event in requirements.expand(book, event):
        action = resolving(trial, decision_event)
        change = deepcopy(decision_event)
        change.pop("literal", None)
        transition(trial, change)
        if decision_event["op"] == "try":
            action = identify(trial, decision_event)
        trial["_facts"] = trial["_facts"].advance(trial, decision_event, action, identify)
    state.clear()
    state.update(trial)


def transition(state, event):
    """Check the concrete command, including earlier versions of stored events."""
    before = {
        key: (row["accept"], row.get("resume") if row.get("state") == "block" else None)
        for key, row in state["items"].items()
        if row["kind"] != "idea"
    }
    reviewed = state.get("review")
    pending = state.get("attempt")
    original = tuple(state.get("anchors", []))
    update(state, event)
    op = event["op"]
    if (
        pending
        and op == "withdraw"
        and not (pending.get("verify") or pending.get("mode") == "read")
    ):
        key = pending["id"]
        row = state["items"][key]
        saved = row.get("pending") or state.get("attempt")
        require(
            saved and all(saved.get(k) == v for k, v in pending.items()),
            "未确认的操作丢失，变更未保存。请先核实实际结果",
        )
    if original and not (op == "adopt" and "prior" in event):
        requirements.match(original, state.get("anchors", []))
    rows = state["items"]
    if op == "add" and event["origin"] != "idea":
        before[event["id"]] = event["item"]["accept"], None
    if op == "adopt" and "brief" in event:
        before.update({key: (v, None) for key, v in event["brief"].items() if key not in before})
    for key, (accept, resume) in before.items():
        row = rows.get(key)
        require(
            row and row["kind"] != "idea" and row["accept"] == accept,
            f"承诺 {key} 被改写或丢失，本次操作未保存",
        )
        if not resume or (key == event.get("id") and op in ("block", "reopen", "withdraw")):
            continue
        if row.get("auto") and row.get("state") == "withdraw":
            continue  # A private defect follows its withdrawn parent.
        require(
            row.get("state") == "block" and row.get("resume") == resume,
            f"操作意外清除了 {key} 的外部阻碍，本次操作未保存",
        )

    if "brief" not in state:
        return  # A pre-upgrade pause or resume.
    retain = op in ("pause", "resume") or (op == "add" and event["origin"] == "idea")
    expected = event.get("audit") if op == "finish" else reviewed if retain else None
    require(state.get("review") == expected, "复核结果与本次操作不符，本次操作未保存")


def check_view(state, result):
    """Validate the public answer against raw commitments, including read-only recovery."""
    rows = state["items"]
    if "_facts" in state:
        state["_facts"].check(state, identify)
    if isinstance(state.get("review"), list):
        requirements.verify(rows, state.get("anchors"), state["review"], state.get("bindings"))
    for key, accept in state.get("brief", {}).items():
        row = rows.get(key)
        require(
            row and row["kind"] != "idea" and row["accept"] == accept,
            f"进度与原承诺 {key} 不符，请核对历史记录",
        )
    outstanding = set(operations.cancelled_pending(state))
    strict = "bindings" in state
    versioned_keys = artifacts.versioned(rows) if strict else set()
    if strict:
        active = {
            k
            for k, row in rows.items()
            if row.get("origin") == "bug" and row.get("state") != "withdraw"
        }
        require(active == required_defects(rows), "修复范围与有效承诺不符，请核对撤回和依赖")
    for key, row in rows.items():
        if row["kind"] == "idea" or row.get("state") == "withdraw":
            continue
        if row.get("state") != "pass":
            outstanding.add(key)
            continue
        if "brief" not in state:
            continue  # Old records undergo the version check when adopted.
        require(
            not incompatible(
                rows, row, row.get("build"), strict=strict, required=key in versioned_keys
            )
            and (key not in versioned_keys or row.get("build")),
            f"{key} 的前置验收已失效，请核对该项的版本和历史记录",
        )
        if strict:
            artifacts.check_delivery_build(rows, key, row.get("build"))
        if strict and row.get("files"):
            artifacts.check_files(rows, row, row["files"], row.get("derived"))
        require(
            not artifacts.requires_file(row) or (row.get("build") and row.get("files")),
            f"{key} 缺少交付文件或版本，请核对历史记录",
        )

    require(set(result["remaining"]) == outstanding, "待办与原承诺不符，请核对历史记录")
    action = result["action"]
    proposed = {result.get("alternative"), *result.get("available", ())}
    if action in ("work", "change"):
        proposed.add(result["next"])
    require(
        not proposed.intersection(result["blocked"]), "受阻事项不能同时列为可做，请核对恢复条件"
    )
    require((action == "pause") == bool(state.get("paused")), "暂停状态不符，请核对历史记录")
    if action != "pause":
        require((action == "inspect") == bool(state.get("attempt")), "待确认的操作与进度不符")
    closed = (
        bool(state.get("review"))
        and not historical_verdict(state)
        and not (outstanding or state.get("attempt") or state.get("paused"))
    )
    require(
        result["complete"] == (action == "deliver") == closed,
        "收尾结论与实际进度不符，已阻止本次操作。请用 --history 核对原记录",
    )


def update(state, e, *, historical=False, replay=False):
    require(isinstance(e, dict) and isinstance(e.get("op"), str), "缺少 op 操作")
    op, items = e["op"], state["items"]
    pick = decision(state)
    parked = operations.parked_receipt(state, e)
    # Permission to acknowledge a parked receipt follows that request's phase.
    # The foreground task keeps its identity, priority and evidence.
    action = "inspect" if parked else pick["action"]
    # v0.10 could start lower-priority work or finish without a separate review.
    if not historical or state.get("paused") or op not in ("try", "finish"):
        require(
            policy.permits(action, op),
            f"当前阶段 {pick['action']} 不允许此操作。{pick['reason']}",
        )
    if op in ("pause", "resume"):
        fields(e, "op evidence")
        words(e["evidence"])
        state["paused"] = e["evidence"] if op == "pause" else ""
        return
    attempt = parked or state.get("attempt")
    if op == "adopt" and "part" in e:
        fields(e, "op id part anchors evidence")
        token(e["id"])
        words(e["evidence"])
        requirements.attach_history(state, e)
        state.pop("review", None)
        return
    if op == "adopt" and "bindings" in e:
        fields(e, "op bindings anchors prior")
        require(
            "brief" in state and "bindings" not in state, "仅在旧任务首次接续时补录原文对应关系"
        )
        requirements.match(state.get("anchors", []), e["prior"])
        state["bindings"] = requirements.initial(items, e["anchors"], e["bindings"])
        state["anchors"] = e["anchors"]
        reconcile_defects(state)
        recheck_inputs(items)
        protect_attempt(state, replay=False)
        recover_attempt(state)
        state.pop("review", None)
        return
    if op == "adopt":
        fields(e, "op brief", "affects reason")
        impact = {k: e[k] for k in ("affects", "reason") if k in e}
        require(
            "brief" not in state and isinstance(e["brief"], dict) and e["brief"],
            "仅接续旧任务时，按原约定补录 brief",
        )
        require(not impact or e["brief"].keys() - items.keys(), "仅补漏时声明影响范围")
        require(
            not attempt or not impact.get("affects"),
            "先接续原事项并核对已有成果，再用 add 补漏和指定影响范围",
        )
        for key, accept in e["brief"].items():
            token(key)
            words(accept)
            if key not in items:
                add(
                    state,
                    dict(
                        op="add",
                        origin="gap",
                        id=key,
                        item=dict(kind="must", accept=accept),
                        source="补录原始约定",
                        **impact,
                    ),
                    False,
                )
            else:
                require(
                    items[key]["kind"] != "idea" and items[key]["accept"] == accept,
                    "请保留原承诺，并把新增事项单列",
                )
        require(set(order(items)) <= e["brief"].keys(), "请覆盖全部旧承诺")
        for key in order(items):
            row = items[key]
            if row.get("state") == "pass" and incompatible(items, row, row.get("build")):
                invalidate(items, key, "旧验收与前置结果不一致，按同一版本复验")
        state["brief"] = e["brief"]
        state.pop("review", None)
        return
    require(historical or "brief" in state, "旧进度只供回读，先用 adopt 复核原约定再接续")
    if op == "finish":
        if replay and "anchors" not in state and "audit" not in e:
            # Recorded before source snapshots existed. No new write uses this path.
            fields(e, "op checked evidence", "files")
            checked = e["checked"]
            require(
                historical
                or (
                    isinstance(checked, list)
                    and sorted(token(k) for k in checked) == sorted(order(items))
                ),
                "旧版复核清单不符",
            )
            words(e["evidence"])
            review = e["evidence"]
        else:
            fields(e, "op anchors audit", "files")
            requirements.match(state.get("anchors", []), e["anchors"])
            if not replay:
                if "anchors" in state:
                    require(
                        state["anchors"] == e["anchors"],
                        "原文增加了段落。请先用 add 补录漏项和完整原文，或登记后续变更",
                    )
                if "bindings" not in state:
                    state["bindings"] = requirements.initial(items, e["anchors"])
            requirements.verify(items, e["anchors"], e["audit"], state.get("bindings"))
            review = e["audit"]
        require(
            artifacts.final_files(items, e.get("files", [])),
            "最终文件与验收时不一致。按原清单用 --file 核对用户能拿到的每一份文件",
        )
        if "anchors" in e:
            state["anchors"] = e["anchors"]
        state["review"] = review
        state.pop("change", None)
        return
    if op == "try":
        begin(state, e, pick, historical, replay=replay)
        requirements.start_work(state, e)
        return
    change = None
    restoring = op == "reopen" and "anchors" in e
    if not replay and (op in ("add", "withdraw") or restoring) and e.get("origin") != "idea":
        if "bindings" not in state and "anchors" in state:
            state["bindings"] = requirements.initial(items, state["anchors"])
        if "bindings" in state:
            change = e
            e = {
                k: v
                for k, v in e.items()
                if k not in ("part", "anchors", "restates", "joins", "also")
            }
        elif op == "withdraw" or restoring or e.get("origin") == "request":
            raise Stop("旧记录缺少原文。请先用 adopt 提供 request 和 bindings")
    elif op == "withdraw" or (op == "add" and e.get("origin") == "request"):
        if "anchors" in state or "anchors" in e:
            e = dict(e)
            changes = e.pop("anchors", None)
            require(changes, "请提供这次变更的原始要求")
            # One instruction can both withdraw a promise and add a replacement.
            # Re-reading the same change (or the full updated source) is idempotent.
            current = state.get("anchors", [])
            if changes[: len(current)] == current:
                state["anchors"] = changes
            elif current[-len(changes) :] != changes:
                state["anchors"] = current + changes
    if op == "add":
        add(state, e, historical)
        if e["origin"] == "idea":
            return
    else:
        key = token(e.get("id"))
        require(key in items and items[key]["kind"] != "idea", "不是已约定的事项")
        row = items[key]
        extra = {"block": " resume", "detach": " parent"}.get(op, "")
        options = {"pass": "files applied skip derived", "progress": "effect"}
        fields(e, "op id evidence" + extra, options.get(op, ""))
        require("derived" not in e or e.get("files"), "derived 仅随实际生成的文件使用")
        proof = e["evidence"]
        words(proof)
        if op == "first":
            require(key in pick["remaining"] and row.get("state") != "withdraw", "先核对变更范围")
            state["first"] = key
        elif op == "reopen" and "receipt_block" in row:
            require(not restoring, "原请求未确认，先用 reopen 恢复只读核对，不能恢复发布")
            row.pop("receipt_block")
        elif op in ("reopen", "withdraw"):
            if op == "reopen":
                if not replay and not state.get("_v14"):
                    require(not row.get("auto"), "请恢复原承诺，不单独恢复已撤回的附属修复")
                    require(
                        (row.get("state") == "withdraw") == restoring,
                        "仅恢复已撤回事项时提供用户新要求 request，普通复验不附原文",
                    )
                require(
                    row.get("state") in ("pass", "block", "withdraw"), "仅重开已验、受阻或撤回事项"
                )
            if op == "withdraw" and not (replay or state.get("_v15") or state.get("_v14")):
                operations.park_block(row)
            change_scope(state, key, proof, op == "withdraw")
            if op == "reopen":
                operations.restore_block(row)
            if replay:
                prior_defects(state, proof)
            else:
                reconcile_defects(state)
            protect_attempt(state, replay=replay)
        elif op == "detach":
            parent = token(e["parent"])
            require(
                parent in row.get("needs", []) and items[parent].get("state") == "withdraw",
                "只能移除已经撤回的前置关系",
            )
            row["needs"].remove(parent)
            invalidate(items, key, proof)
        elif op == "block":
            words(e["resume"])
            require(
                key in pick["remaining"] and (not attempt or attempt["id"] == key),
                "先核对当前尝试或已验收结果",
            )
            if replay or state.get("_v14"):
                if attempt and attempt.get("interrupted"):
                    row["pending"] = attempt
                state.pop("attempt", None)
            else:
                operations.interrupt(state, park=True)
            if not row.get("pending", {}).get("full"):
                operations.set_sample(row)
            if row.get("state") == "withdraw":
                row["receipt_block"] = dict(evidence=proof, resume=e["resume"])
            else:
                row.update(state=op, evidence=proof, resume=e["resume"])
        else:
            require(attempt and attempt["id"] == key, "缺少对应的尝试，先查当前进度")
            prior = (
                op == "pass"
                and attempt.get("verify")
                and artifacts.Target.for_item(items, key).prior(row)
            )
            if not replay and not state.get("_v14"):
                if operations.result(
                    row,
                    attempt,
                    e,
                    version(attempt),
                    signature(attempt["method"]),
                    legacy=state.get("_v15", False),
                    refused_before=(
                        state["_facts"].budget(identify(state, attempt)) != facts.Budget.fresh
                        if "_facts" in state and e.get("effect") == "absent"
                        else None
                    ),
                ):
                    op = "stalled"
            elif attempt.get("interrupted"):
                require(
                    op == "progress" and e.get("effect") in ("done", "absent"),
                    "先核实原操作，progress 须说明 effect 是 done 还是 absent。无法判断用 block",
                )
                if e["effect"] == "done":
                    row["verify_only"] = version(attempt)
                    row["submitted_method"] = signature(attempt["method"])
            else:
                require("effect" not in e, "只有中断后核实原操作时填写 effect")
            # A new build or a full run can truthfully produce the same observation.
            observed = [
                signature(proof, legacy=historical),
                version(attempt),
                attempt.get("full", False),
            ]
            require(
                historical
                or op == "stalled"
                or "effect" in e
                or observed not in row.get("observed", []),
                "不要把旧证据重复当作进展，无变化请记录 stalled",
            )
            # A confirmed non-execution consumes retry allowance, not preflight
            # evidence. A scope change may already have invalidated that evidence.
            if e.get("effect") != "absent" or not attempt.get("full"):
                operations.set_sample(row)
            if op == "sample":
                require(
                    not attempt.get("full") and "build" in attempt,
                    "样本需注明 build，不能是全量操作",
                )
                operations.set_sample(row, version(attempt), verify=attempt.get("verify", False))
            if op == "pass":
                row.pop("verify_only", None)
                row.pop("submitted_method", None)
                require(
                    historical
                    or prior
                    or not incompatible(
                        items,
                        row,
                        version(attempt),
                        strict=not replay,
                        required=not replay
                        and (bool(e.get("files")) or key in artifacts.versioned(items)),
                    ),
                    "旧尝试与前置验收不符，先记录实际结果，再按同版复验",
                )
                answers = {"applied", "skip"}.intersection(e)
                if row.get("lesson"):
                    require(
                        len(answers) == 1,
                        "请以 applied 记录经验改变的操作和结果，或用 skip 说明不适用原因",
                    )
                    response = answers.pop()
                    note = signature(e[response])
                    lesson = row["lesson"]
                    require(
                        note not in {signature(lesson[k]) for k in ("check", "verify", "when")},
                        "请记录这次做了什么或不适用的原因，不能照抄检查",
                    )
                    row[response] = e[response]
                elif answers:
                    require(answers == {"applied"}, "没有选定的经验，请把实际结果写入 evidence")
                    words(e["applied"])
                    row["applied"] = e["applied"]
                if artifacts.requires_file(row):
                    require(e.get("files"), "文件交付必须通过 --file 读取实际验收文件")
                if prior:
                    # Keep the receipt and the original evidence in history. Never transfer
                    # the old files, versions or acceptance to the outstanding target.
                    if "_facts" in state and e.get("files"):
                        state["_facts"].verify_prior(items, key, version(attempt), e)
                    row["verified_prior"] = version(attempt)
                    op = "progress"
                elif "files" in e:
                    require(version(attempt), "请标出实际验收版本")
                    if not replay:
                        artifacts.check_files(
                            items, row, e["files"], e.get("derived"), legacy="_facts" not in state
                        )
                    if "derived" in e:
                        row["derived"] = e["derived"]
                    row["files"] = e["files"]
                    if row.get("output") == "result" and not (
                        replay or state.get("_v14") or state.get("_v15")
                    ):
                        row["file_required"] = True
                    else:
                        row["output"] = "file"
                    if not replay:
                        artifacts.check_delivery_build(items, key, version(attempt))
                if not prior and version(attempt):
                    row["build"] = version(attempt)
            row.setdefault("observed", []).append(observed)
            if row.get("state") != "withdraw":
                row.update(state=op, evidence=proof)
            if parked:
                row.pop("pending")
            else:
                state.pop("attempt")
    if not replay:
        if op in ("add", "detach"):
            reconcile_defects(state)
        if op in ("add", "reopen", "detach", "withdraw"):
            recheck_inputs(items)
        recover_attempt(state)
    if change:
        requirements.change(state, change)
    elif not replay and op not in ("add", "withdraw"):
        requirements.suspend_change(state)
    if op in ("pass", "withdraw") and state.get("first") == e["id"]:
        state.pop("first")
    state.pop("review", None)
