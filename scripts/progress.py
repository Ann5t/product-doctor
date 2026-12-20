"""开放开发的本地验收记录。只读写判断所需的事实，不执行项目命令。"""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from contextlib import closing

if __package__:
    from . import verified_push as vcs
else:
    import verified_push as vcs

ORDER = ("risk", "core", "must", "idea")
Stop = vcs.Stop


def require(ok, message):
    if not ok:
        raise Stop(message)


def token(s):
    require(isinstance(s, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", s),
            "标识只用字母、数字、短横线和下划线，以字母或数字开头，最长 64 字符")
    return s


def words(s):
    require(isinstance(s, str) and s.strip(), "请提供非空文字作为依据")
    return " ".join(s.split()).casefold()


def fields(data, required, optional=""):
    require(isinstance(data, dict), "需要 JSON 对象")
    missing = set(required.split()) - data.keys()
    require(not missing, "缺少字段 " + " ".join(sorted(missing)))
    require(data.keys() <= set((required + " " + optional).split()), "存在不支持的字段，请核对参数")


def validate_item(item):
    fields(item, "kind accept", "needs")
    words(item["accept"])
    require(item["kind"] in ORDER, "kind 选 risk、core、must 或 idea")
    needs = item.get("needs", [])
    require(isinstance(needs, list) and len({token(v) for v in needs}) == len(needs),
            "needs 必须是无重复的依赖标识数组")


def order(items, first=None):
    """A prerequisite inherits the urgency of what it unlocks. Never promote an idea."""
    result, visiting = [], set()

    def visit(key):
        require(key in items and items[key]["kind"] != "idea", "不能依赖缺失项或可选想法")
        require(key not in visiting, "事项循环依赖")
        if key in result:
            return
        visiting.add(key)
        for parent in items[key].get("needs", []):
            visit(parent)
        visiting.remove(key)
        result.append(key)

    for key in sorted(items, key=lambda k: (k != first, ORDER.index(items[k]["kind"]))):
        if items[key]["kind"] != "idea":
            visit(key)
    return result


def start(plan):
    fields(plan, "goal source items")
    words(plan["goal"])
    words(plan["source"])
    items = plan["items"]
    require(isinstance(items, dict) and items, "请列出原约定及验收条件")
    for key, item in items.items():
        token(key)
        validate_item(item)
    order(items)
    return plan


def decision(state):
    items = state["items"]
    remaining = [k for k in order(items, state.get("first"))
                 if items[k].get("state") not in ("pass", "withdraw")]
    ready = [k for k in remaining if items[k].get("state") != "block"
             and not set(items[k].get("needs", [])).intersection(remaining)]
    # After an uninformative attempt, prefer an independent obligation to a
    # retry. Never displace a safety issue or the user's explicit direction.
    if ready and not state.get("first") and items[ready[0]]["kind"] != "risk":
        ready.sort(key=lambda k: items[k].get("state") == "stalled")
    attempt = state.get("attempt")
    selected = attempt["id"] if attempt else next(iter(ready), None)
    if state.get("paused"):
        action, selected = "pause", None
    elif attempt:
        action = "inspect"
    elif selected:
        action = "change" if items[selected].get("state") == "stalled" else "work"
    elif not state.get("review"):
        action = "review"
    else:
        action = "blocked" if remaining else "deliver"
    reason = {
        "pause": "本次已暂停，不开始新操作",
        "inspect": "已有尝试，先查实际结果，不能直接重做",
        "change": "上次没有新证据，换验证方法或核实阻碍",
        "review": "没有可直接推进的承诺，重读原约定并对照漏项",
        "deliver": "承诺已经核验，不追加可选工作",
        "blocked": "尚有受阻项，保留恢复条件并交付能用的部分",
    }
    if action == "work":
        reason["work"] = "现在交付会缺少 " + items[selected]["accept"]
    return dict(action=action, reason=reason[action], next=selected, complete=action == "deliver",
                alternative=next((k for k in ready if selected and k != selected), None),
                remaining=remaining, blocked=[k for k in remaining if items[k].get("state") == "block"],
                ideas=[k for k in items if items[k]["kind"] == "idea"])


def add(state, event):
    fields(event, "op id item origin source", "parent")
    items, key, item = state["items"], token(event["id"]), event["item"]
    require(key not in items, "标识已存在，不能覆盖原承诺")
    words(event["source"])
    validate_item(item)
    origin = event["origin"]
    require(origin in ("request", "gap", "bug", "idea"), "请区分新约定、漏项、缺陷和想法")
    require((origin == "idea") == (item["kind"] == "idea"), "想法不得自动升级为承诺")
    require((origin == "bug") == ("parent" in event), "仅缺陷需指定 parent")
    if origin == "bug":
        parent = token(event.get("parent"))
        require(parent in items and items[parent]["kind"] != "idea"
                and items[parent].get("state") != "withdraw", "缺陷应关联到受影响的承诺")
        # Recheck the broken promise after its defect has been addressed.
        invalidate(items, parent, event["source"])
        items[parent].setdefault("needs", []).append(key)
    items[key] = dict(item, origin=origin, source=event["source"])
    order(items)


def invalidate(items, key, evidence):
    """Reopen downstream results tied to an invalidated acceptance check."""
    todo = [key]
    while todo:
        current = todo.pop()
        item = items[current]
        item.pop("sample", None)
        item.pop("resume", None)
        item.update(state="open", evidence=evidence)
        todo.extend(k for k, row in items.items() if current in row.get("needs", [])
                    and (row.get("state") == "pass" or "sample" in row))


def begin(state, e, pick):
    fields(e, "op id method why yes no", "build full")
    words(e["why"])
    key = token(e["id"])
    require(key == pick["next"], "请先处理优先事项或核实它的阻碍")
    item = state["items"][key]
    require(words(e["yes"]) != words(e["no"]), "两种结果都不会改变决定，跳过这次投入")
    full = e.get("full", False)
    require(type(full) is bool, "full 只能是布尔值")
    build = words(e["build"]) if "build" in e else None
    if full:
        require(build and item.get("sample") == build, "先用同版代表样本验证，再扩大投入")
    signature = [words(e["method"]), build, full]
    require(signature not in item.get("tried", []), "该方法在相同条件下已经试过，请换方法或核实输入变化")
    item.setdefault("tried", []).append(signature)
    state["attempt"] = e


def update(state, e):
    require(isinstance(e, dict) and "op" in e, "缺少 op 操作")
    op, items = e["op"], state["items"]
    if op in ("pause", "resume"):
        fields(e, "op evidence")
        words(e["evidence"])
        require(bool(state.get("paused")) == (op == "resume"), "核对暂停状态")
        state["paused"] = e["evidence"] if op == "pause" else ""
        return
    require(not state.get("paused"), "已暂停，按用户要求恢复后再继续")
    pick = decision(state)
    attempt = state.get("attempt")
    if op == "finish":
        fields(e, "op checked evidence")
        require(pick["action"] == "review", "还不能收尾，请查看当前决定")
        checked = e["checked"]
        require(isinstance(checked, list) and sorted(token(k) for k in checked) == sorted(order(items)),
                "复核清单不符，漏项先补回，想法不参与验收")
        words(e["evidence"])
        state["review"] = e["evidence"]
        return
    if op == "try":
        require(pick["action"] in ("work", "change"), "没有可开始的工作，先查看当前决定")
        begin(state, e, pick)
        return
    if op == "add":
        require(not attempt, "先记录已开始的尝试结果，避免重复执行")
        add(state, e)
        if e["origin"] == "idea":
            return
    else:
        key = token(e.get("id"))
        require(key in items and items[key]["kind"] != "idea", "不是已约定的事项")
        row = items[key]
        fields(e, "op id evidence" + (" resume" if op == "block" else ""))
        proof = e["evidence"]
        words(proof)
        if op == "first":
            require(not attempt and key in pick["remaining"], "先核对当前尝试和变更范围")
            state["first"] = key
        elif op in ("reopen", "withdraw"):
            require(not attempt, "先核对当前尝试结果")
            if op == "reopen":
                require(row.get("state") in ("pass", "block", "withdraw"), "仅重开已验、受阻或撤回事项")
            invalidate(items, key, proof)
            if op == "withdraw":
                row["state"] = "withdraw"
        elif op == "block":
            words(e["resume"])
            require(key in pick["remaining"] and (not attempt or attempt["id"] == key),
                    "先核对当前尝试或已验收结果")
            state.pop("attempt", None)
            row.pop("sample", None)
            row.update(state=op, evidence=proof, resume=e["resume"])
        else:
            require(op in ("pass", "sample", "progress", "stalled"), "未知操作")
            require(attempt and attempt["id"] == key, "缺少对应的尝试，先查当前进度")
            require(words(proof) not in row.get("observed", []) or op == "stalled",
                    "不要把旧证据重复当作进展，无变化请记录 stalled")
            row.pop("sample", None)
            if op == "sample":
                require(not attempt.get("full") and "build" in attempt, "样本需注明 build，不能是全量操作")
                row["sample"] = words(attempt["build"])
            row.setdefault("observed", []).append(words(proof))
            row.update(state=op, evidence=proof)
            state.pop("attempt")
    if op in ("pass", "withdraw") and state.get("first") == e["id"]:
        state.pop("first")
    state.pop("review", None)


def summary(name, rev, state, detail=False):
    view = dict(job=name, rev=rev, goal=state["goal"], **decision(state))
    if detail:
        view.update(source=state["source"], items={
            k: {f: v for f, v in row.items() if f not in ("tried", "observed")}
            for k, row in state["items"].items()
        })
        for k in ("attempt", "review", "paused", "first"):
            if state.get(k):
                view[k] = state[k]
    return view


def unique(pairs):
    require(len(dict(pairs)) == len(pairs), "JSON 中有重复的字段或事项")
    return dict(pairs)


def ledger(root, job=None, rev=None, event=None, history=False):
    """One append per revision. Resolve the project at the CLI, never from a project file."""
    root = Path(root).resolve()
    require(root.is_dir(), "找不到项目目录")
    project = os.path.normcase(str(root))
    if job is not None:
        token(job)
    write = rev is not None
    # Authorization files may deliberately be readable but not writable.
    path = vcs.user_file("progress.sqlite3", directory="product-doctor-state")
    if write:
        require(job and rev >= 0, "写入需要任务名和当前修订号")
        require(root not in path.resolve().parents, "请用项目目录，进度文件不能落进项目")
        if rev:
            require(path.is_file(), "本机没有该记录，请先核对目录和原约定")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    elif not path.is_file():
        require(not job, "没有该任务，请核对项目和名称")
        return []

    uri = path.as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        if write:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS steps (
                project TEXT, job TEXT, rev INTEGER, event TEXT NOT NULL,
                PRIMARY KEY(project,job,rev)) WITHOUT ROWID""")
        sql = "SELECT job, rev, event FROM steps WHERE project=?"
        args = [project]
        if job:
            sql += " AND job=?"
            args.append(job)
        tasks, log = {}, []
        for name, number, data in db.execute(sql + " ORDER BY job,rev", args):
            entry = json.loads(data, object_pairs_hook=unique)
            if history:
                log.append(dict(rev=number, event=json.loads(data)))
            previous, state = tasks.get(name, (0, None))
            require(number == previous + 1, "进度记录不连续，请先核实")
            if previous:
                update(state, entry)
            else:
                state = start(entry)
            tasks[name] = number, state
        if not job:
            return [summary(name, *row) for name, row in tasks.items()]
        current, state = tasks.get(job, (0, None))
        if write:
            require(rev == current, "进度已变或同名任务存在，请读回后再决定")
            data = json.dumps(event, ensure_ascii=False)
            if current:
                update(state, event)
            else:
                state = start(event)
            current += 1
            db.execute("INSERT INTO steps VALUES (?,?,?,?)", (project, job, current, data))
        require(state is not None, "没有该任务，请核对项目和名称")
        return log if history else summary(job, current, state, detail=not write)


def after_delivery(root):
    """Git verification is independent. No changes to state, permissions or the Git receipt."""
    try:
        for row in ledger(root):
            if row["action"] not in ("deliver", "pause", "blocked"):
                print(f"本地进度 {row['job']} · {row['action']} · 待验 {len(row['remaining'])} 项。"
                      "仅在同一委托内按 progress.py 的决定接续。", file=sys.stderr)
    except (OSError, ValueError, sqlite3.Error, Stop, RecursionError):
        print("未能核对本地任务进度，请单独确认。GitHub 回执不受影响。", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("root", type=Path, help="项目目录。省略任务名时只读列出本项目任务")
    parser.add_argument("job", nargs="?", help="同一委托跨会话复用的短名")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--start", action="store_true", help="从标准输入读取初始验收清单")
    mode.add_argument("--at", type=int, help="仅当修订号仍相符时，从标准输入追加一个操作")
    mode.add_argument("--history", action="store_true", help="只读显示原约定及后续操作")
    args = parser.parse_args()
    try:
        if args.history or args.start or args.at is not None:
            require(args.job, "此操作需要任务名")
        if args.at is not None:
            require(args.at > 0, "修订号须大于零")
        event, rev = None, args.at
        if args.start or rev is not None:
            if args.start:
                rev = 0
            event = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"), object_pairs_hook=unique)
        response = ledger(args.root, args.job, rev, event, args.history)
        print(json.dumps(response, ensure_ascii=False))
        return 0
    except Stop as exc:
        print(exc, file=sys.stderr)
    except (sqlite3.Error, OSError) as exc:
        code = getattr(exc, "sqlite_errorname", type(exc).__name__)
        print(f"进度读取或保存失败（{code}），核对用户目录 product-doctor-state 及写入权限。", file=sys.stderr)
    except (ValueError, RecursionError):
        print("请核对 UTF-8 JSON 和本地记录，勿覆盖旧记录。", file=sys.stderr)
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
