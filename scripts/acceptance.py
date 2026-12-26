"""Decide from registered obligations. Never run project operations here."""

import re
import unicodedata

if __package__:
    from . import policy, requirements
    from . import verified_push as vcs
else:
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
    fields(item, "kind accept", "needs after output")
    words(item["accept"])
    require(item["kind"] in ORDER, "kind 选 risk、core、must 或 idea")
    require(item.get("output") in (None, "file", "result"), "output 选 file 或 result")
    require(all(isinstance(item.get(k, []), list) for k in ("needs", "after")), "依赖应为数组")
    require(len({token(v) for v in edges(item)}) == len(edges(item)), "依赖标识不能重复")


def order(items, first=None):
    """A prerequisite inherits the urgency of what it unlocks. Never promote an idea."""
    result, visiting = [], set()

    def visit(key):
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


def start(plan, *, legacy=False):
    fields(plan, "goal source" if legacy else "goal source brief", "items anchors")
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
    order(items)
    return dict(plan, items=items)


def protected(items, first):
    pending = [k for k, v in items.items() if k == first or v["kind"] == "risk"]
    result = set()
    while pending:
        key = pending.pop()
        if key not in result and items[key].get("state") not in ("withdraw", "pass", "block"):
            result.add(key)
            pending.extend(edges(items[key]))
    return result


def candidates(state):
    items, first = state["items"], state.get("first")
    remaining = [
        k for k in order(items, first) if items[k].get("state") not in ("pass", "withdraw")
    ]
    # A cancelled prerequisite cannot stand in for a verified one. "after" is order only.
    ready = [
        k
        for k in remaining
        if items[k].get("state") != "block"
        and not set(edges(items[k])).intersection(remaining)
        and all(items[d].get("state") == "pass" for d in items[k].get("needs", []))
    ]
    urgent = protected(items, first)
    ready.sort(
        key=lambda k: policy.defer(stalled=items[k].get("state") == "stalled", urgent=k in urgent)
    )
    return remaining, ready, urgent


def decision(state):
    items = state["items"]
    remaining, ready, _ = candidates(state)
    attempt = state.get("attempt")
    selected = attempt["id"] if attempt else next(iter(ready), None)
    action = policy.choose(
        paused=bool(state.get("paused")),
        pending=bool(attempt),
        ready=bool(ready),
        stalled=bool(selected and items[selected].get("state") == "stalled"),
        reviewed=bool(state.get("review")),
        unfinished=bool(remaining),
    )
    if action == "pause":
        selected = None
    reason = {
        "pause": "本次已暂停，不开始新操作",
        "inspect": "已有尝试，先查实际结果，不能直接重做",
        "change": "上次没有新证据，换验证方法或核实阻碍",
        "review": "用 --scan 重读原要求和补充，逐段核实交付，漏项先补回",
        "deliver": "承诺已经核验，不追加可选工作",
        "blocked": "尚有受阻项，保留恢复条件并交付能用的部分",
    }
    if action == "work":
        reason["work"] = "现在交付会缺少 " + items[selected]["accept"]
    return dict(
        action=action,
        reason=reason[action],
        next=selected,
        complete=action == "deliver",
        alternative=next((k for k in ready if selected and k != selected), None),
        remaining=remaining,
        blocked=[
            k
            for k in remaining
            if items[k].get("state") == "block"
            or any(items[d].get("state") == "withdraw" for d in items[k].get("needs", []))
        ],
        ideas=[k for k in items if items[k]["kind"] == "idea"],
    )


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
        invalidate(items, parent, event["source"])
        items[parent].setdefault("needs", []).append(key)
    elif origin != "idea" and not historical:
        outputs = [k for k, v in items.items() if v.get("output") and v.get("state") != "withdraw"]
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
                not any(v.get("state") == "pass" or "sample" in v for v in items.values()),
                "已验工作未标出交付物，请用 affects 和 reason 明确哪些结论需重验",
            )
        for target in outputs:
            invalidate(items, target, event["source"])
            items[target].setdefault("needs", []).append(key)
    items[key] = dict(item, origin=origin, source=event["source"])
    if origin == "bug":
        items[key]["parent"] = parent
    order(items)


def invalidate(items, key, evidence, *, explicit=False):
    """Invalidate accepted results, never erase an unrelated environmental blocker."""
    pending = [key]
    seen = set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        row = items[current]
        if row.get("state") not in ("block", "withdraw") or (explicit and current == key):
            for name in ("sample", "resume", "build", "files", "applied", "skip", "lesson", "auto"):
                row.pop(name, None)
            row.update(state="open", evidence=evidence)
        pending.extend(k for k, v in items.items() if current in v.get("needs", []))


def change_scope(state, key, proof, withdraw):
    items = state["items"]
    invalidate(items, key, proof, explicit=True)
    if withdraw:
        items[key]["state"] = "withdraw"
    # Only defects owned solely by cancelled work disappear. Keep shared fixes.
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


def versioned(items):
    pending = [k for k, v in items.items() if v.get("output") and v.get("state") != "withdraw"]
    result = set()
    while pending:
        key = pending.pop()
        if key not in result:
            result.add(key)
            pending.extend(items[key].get("needs", []))
    return result


def begin(state, e, pick, historical):
    fields(e, "op id method why yes no", "build full instead lesson change")
    words(e["why"])
    key = token(e["id"])
    if not historical and key != pick["next"]:
        _, ready, urgent = candidates(state)
        require(
            policy.can_switch(
                ready=key in ready, urgent=pick["next"] in urgent, explained="instead" in e
            ),
            "请先处理优先或前置事项。改做独立事项时用 instead 说明取舍",
        )
        words(e["instead"])
    item = state["items"][key]
    require(
        historical or signature(e["yes"]) != signature(e["no"]),
        "两种结果都不会改变决定，跳过这次投入",
    )
    full = e.get("full", False)
    require(type(full) is bool, "full 只能是布尔值")
    build = version(e)
    if not historical:
        required = key in versioned(state["items"])
        require(not required or build, "交付物和对应的验收项需用 build 标明实际版本")
        for parent in item.get("needs", []):
            row = state["items"][parent]
            require(
                compatible(row, build, required),
                "前置项 " + parent + " 尚未按同一版本验收，请重开复验。独立顺序用 after",
            )
        require(
            policy.scale(
                full=full, versioned=bool(build), sample_matches=item.get("sample") == build
            ),
            "先用同版代表样本验证，再扩大投入",
        )
    method = signature(e["method"], legacy=historical)
    if not historical and item.get("state") == "stalled":
        for previous, target, large in item.get("tried", []):
            if (
                (target, large) == (build, full)
                and sorted(previous) == sorted(method)
                and previous != method
            ):
                require(
                    "change" in e
                    and signature(e["change"]) not in (previous, method)
                    and len(signature(e["change"])) >= 5,
                    "上次没有进展。顺序确实会改变结果时用 change 写明区别，否则改用新样本",
                )
    identity = [method, build, full]
    require(
        historical or identity not in item.get("tried", []),
        "相同版本已试过此方法，请更换验证途径或核实输入变化",
    )
    item.setdefault("tried", []).append(identity)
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


def incompatible(items, row, build):
    # Legacy tasks did not require build labels. Respect those that were recorded.
    return any(not compatible(items[key], build, False) for key in row.get("needs", []))


def apply_checked(state, event):
    """Check the concrete write before it can enter the ledger. Old entries remain readable."""
    before = {
        key: (row["accept"], row.get("resume") if row.get("state") == "block" else None)
        for key, row in state["items"].items()
        if row["kind"] != "idea"
    }
    reviewed = state.get("review")
    original = tuple(state.get("anchors", []))
    update(state, event)
    op = event["op"]
    if original:
        requirements.match(original, state.get("anchors", []))
    rows = state["items"]
    if op == "add" and event["origin"] != "idea":
        before[event["id"]] = event["item"]["accept"], None
    if op == "adopt":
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
    if isinstance(state.get("review"), list):
        requirements.verify(rows, state.get("anchors"), state["review"])
    for key, accept in state.get("brief", {}).items():
        row = rows.get(key)
        require(
            row and row["kind"] != "idea" and row["accept"] == accept,
            f"进度与原承诺 {key} 不符，请核对历史记录",
        )
    outstanding = set()
    for key, row in rows.items():
        if row["kind"] == "idea" or row.get("state") == "withdraw":
            continue
        if row.get("state") != "pass":
            outstanding.add(key)
            continue
        if "brief" not in state:
            continue  # Old records undergo the version check when adopted.
        require(
            not incompatible(rows, row, row.get("build")),
            f"{key} 的前置验收已失效，请核对该项的版本和历史记录",
        )
        require(
            row.get("output") != "file" or (row.get("build") and row.get("files")),
            f"{key} 缺少交付文件或版本，请核对历史记录",
        )

    require(set(result["remaining"]) == outstanding, "待办与原承诺不符，请核对历史记录")
    action = result["action"]
    require((action == "pause") == bool(state.get("paused")), "暂停状态不符，请核对历史记录")
    if action != "pause":
        require((action == "inspect") == bool(state.get("attempt")), "待确认的操作与进度不符")
    closed = bool(state.get("review")) and not (
        outstanding or state.get("attempt") or state.get("paused")
    )
    require(
        result["complete"] == (action == "deliver") == closed,
        "收尾结论与实际进度不符，已阻止本次操作。请用 --history 核对原记录",
    )


def update(state, e, *, historical=False, replay=False):
    require(isinstance(e, dict) and isinstance(e.get("op"), str), "缺少 op 操作")
    op, items = e["op"], state["items"]
    pick = decision(state)
    # v0.10 could start lower-priority work or finish without a separate review.
    if not historical or state.get("paused") or op not in ("try", "finish"):
        require(
            policy.permits(pick["action"], op),
            f"当前阶段 {pick['action']} 不允许此操作。{pick['reason']}",
        )
    if op in ("pause", "resume"):
        fields(e, "op evidence")
        words(e["evidence"])
        state["paused"] = e["evidence"] if op == "pause" else ""
        return
    attempt = state.get("attempt")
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
            requirements.verify(items, e["anchors"], e["audit"])
            review = e["audit"]
        expected = [
            list(x)
            for x in sorted(
                {
                    tuple(f)
                    for row in items.values()
                    if row.get("state") == "pass"
                    for f in row.get("files", [])
                }
            )
        ]
        require(
            sorted(e.get("files", [])) == expected,
            "最终文件与验收时不一致。按原清单用 --file 核对用户能拿到的每一份文件",
        )
        if "anchors" in e:
            state["anchors"] = e["anchors"]
        state["review"] = review
        return
    if op == "try":
        begin(state, e, pick, historical)
        return
    if op == "withdraw" or (op == "add" and e.get("origin") == "request"):
        if not replay or "anchors" in state or "anchors" in e:
            e = dict(e)
            changes = e.pop("anchors", None)
            require(changes, "请提供这次变更的原始要求")
            # One instruction can both withdraw a promise and add a replacement.
            # Re-reading the same change (or the full updated source) is idempotent.
            current = state.get("anchors", [])
            if changes[:len(current)] == current:
                state["anchors"] = changes
            elif current[-len(changes):] != changes:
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
        fields(e, "op id evidence" + extra, "files applied skip" if op == "pass" else "")
        proof = e["evidence"]
        words(proof)
        if op == "first":
            require(key in pick["remaining"], "先核对变更范围")
            state["first"] = key
        elif op in ("reopen", "withdraw"):
            if op == "reopen":
                require(
                    row.get("state") in ("pass", "block", "withdraw"), "仅重开已验、受阻或撤回事项"
                )
            change_scope(state, key, proof, op == "withdraw")
            if attempt:
                active = items[attempt["id"]]
                if active.get("state") == "withdraw" or any(
                    items[parent].get("state") != "pass" for parent in active.get("needs", [])
                ):
                    state.pop("attempt")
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
            state.pop("attempt", None)
            row.pop("sample", None)
            row.update(state=op, evidence=proof, resume=e["resume"])
        else:
            require(attempt and attempt["id"] == key, "缺少对应的尝试，先查当前进度")
            require(
                historical or op == "stalled" or signature(proof) not in row.get("observed", []),
                "不要把旧证据重复当作进展，无变化请记录 stalled",
            )
            row.pop("sample", None)
            if op == "sample":
                require(
                    not attempt.get("full") and "build" in attempt,
                    "样本需注明 build，不能是全量操作",
                )
                row["sample"] = version(attempt)
            if op == "pass":
                require(
                    historical or not incompatible(items, row, version(attempt)),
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
                        len(note) >= 5
                        and note not in ("不适用本次任务", "本次任务不适用", "已经检查通过")
                        and note not in {signature(lesson[k]) for k in ("check", "verify", "when")},
                        "需说明实际结果或排除依据，不能照抄检查",
                    )
                    row[response] = e[response]
                else:
                    require(not answers, "本次未推荐经验，请将实际结果写入 evidence")
                if row.get("output") == "file":
                    require(e.get("files"), "文件交付必须通过 --file 读取实际验收文件")
                if "files" in e:
                    require(version(attempt), "请标出实际验收版本")
                    for dep in row.get("needs", []):
                        earlier = dict(items[dep].get("files", []))
                        require(
                            all(earlier.get(name, digest) == digest for name, digest in e["files"]),
                            "同版同名文件内容不同，请核实用户下载的实际文件",
                        )
                    row["files"] = e["files"]
                    row["output"] = "file"
                if version(attempt):
                    row["build"] = version(attempt)
            row.setdefault("observed", []).append(signature(proof, legacy=historical))
            row.update(state=op, evidence=proof)
            state.pop("attempt")
    if op in ("pass", "withdraw") and state.get("first") == e["id"]:
        state.pop("first")
    state.pop("review", None)
