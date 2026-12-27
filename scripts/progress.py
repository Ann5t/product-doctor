"""开放开发的本地验收记录。只读写判断所需的事实，不执行项目命令。"""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

if __package__:
    from . import history as history_rules
    from . import lessons, locations, migration, requirements
    from . import verified_push as vcs
    from .acceptance import (
        Stop,
        check_view,
        decision,
        historical_verdict,
        preview,
        require,
        start,
        token,
    )
    from .artifacts import receipts, requires_file
    from .history import advance as apply_checked
    from .migration import unique
else:
    import history as history_rules
    import lessons
    import locations
    import migration
    import requirements
    import verified_push as vcs
    from acceptance import (
        Stop,
        check_view,
        decision,
        historical_verdict,
        preview,
        require,
        start,
        token,
    )
    from artifacts import receipts, requires_file
    from history import advance as apply_checked
    from migration import unique


def summary(name, rev, state, detail=False, *, registered=False):
    view = dict(job=name, rev=rev, goal=state["goal"], **decision(state))
    rows = state["items"]
    withdrawn = [key for key, row in rows.items() if row.get("state") == "withdraw"]
    if withdrawn or any(r.get("origin") in ("request", "gap") for r in rows.values()):
        active = [
            row["accept"]
            for key, row in rows.items()
            if key not in withdrawn and row["kind"] != "idea" and row.get("origin") != "bug"
        ]
        view["goal"] = "、".join(active) or "原有事项均已撤回"
        view["withdrawn"] = withdrawn
        if detail:
            view["original_goal"] = state["goal"]
    if withdrawn:
        view["pending_effects"] = [k for k in withdrawn if k in view["remaining"]]
        view["withdrawn_effects"] = {
            k: rows[k]["last_effect"]
            for k in withdrawn
            if k not in view["pending_effects"] and "last_effect" in rows[k]
        }
        view["withdrawn_observed"] = {
            k: list(rows[k]["observed_builds"]) for k in withdrawn if rows[k].get("observed_builds")
        }
        view["withdrawn_applied"] = {
            k: list(rows[k]["applied_builds"]) for k in withdrawn if rows[k].get("applied_builds")
        }
    if registered and view["action"] == "inspect":
        view["reason"] = (
            "已登记回读。只核实已有结果，不重复原操作"
            if state["attempt"].get("verify")
            else "已登记尝试。尚未执行时做一次，已发出时先查结果"
        )
    if view["action"] in ("inspect", "work", "change"):
        chosen = rows[view["next"]].get("lesson")
        if chosen:
            view["lesson"] = chosen
        elif view["action"] != "inspect":
            view["lesson_index"] = "python -B scripts/lessons.py"
    if state.get("_legacy_parts"):
        view["legacy_parts"] = "复用原段号，请在 --scan 时加 --legacy-parts"
    if view["next"]:
        row = state["items"][view["next"]]
        if "_facts" in state:
            view.update(state["_facts"].guidance(view["next"]))
        if row.get("output"):
            view["output"] = row["output"]
        if requires_file(row):
            view["file_required"] = True
        if row.get("expected_files"):
            view["expected_files"] = row["expected_files"]
        if row.get("expected_variants"):
            view["expected_variants"] = row["expected_variants"]
        if (state.get("attempt") or {}).get("interrupted"):
            view["confirm_effect"] = True
        if "verify_only" in row:
            view["verify_only"] = True
            view["verify_build"] = row["verify_only"]
        if row.get("applied_builds"):
            view["applied_builds"] = list(row["applied_builds"])
        if row.get("observed_builds"):
            view["observed_builds"] = list(row["observed_builds"])
        if "sample" in row:
            view["sample_build"] = row["sample"]
            view["sample_verify"] = row.get("sample_verify", False)
        if "verified_prior" in row:
            view["verified_prior"] = row["verified_prior"]
        versions = {
            key: state["items"][key]["build"]
            for key in row.get("needs", [])
            if state["items"][key].get("build")
        }
        if versions:
            view["needs_build"] = versions
    preview(state, view)
    if state.get("_historical_review"):
        view["historical_review"] = "沿用旧版复核结论，迁移没有重新验收或执行操作"
    if historical_verdict(state):
        view["historical_complete"] = not (
            view["remaining"] or state.get("attempt") or state.get("paused")
        )
    if "brief" not in state:
        view["legacy"] = "旧版记录。继续同一委托前用 adopt 核对原约定"
    if "anchors" in state:
        view["request_parts"] = len(state["anchors"])
        if "_facts" in state and (not state["_facts"].literal or None in state["_facts"].literal):
            view["source_note"] = "旧版记录缺少部分连接处摘要，须从原件核实。"
        if "bindings" in state:
            if detail or not state.get("review"):
                view["bindings"] = state["bindings"]
            missing = requirements.unbound(state)
            if missing:
                view["unbound_parts"] = missing
                if "part" not in view.get("next_step", {}) and view["action"] in (
                    "work",
                    "change",
                    "review",
                ):
                    if requirements.pending_message(state, missing[0]):
                        view["reason"] += (
                            f"。第 {missing[0]} 段变更待查，已被后文取代的指令用 adopt 补记"
                        )
                    else:
                        view["reason"] += f"。原文第 {missing[0]} 段尚未登记，先核对并用 add 补漏"
        else:
            view["legacy_bindings"] = "旧记录未预先关联原文。多段对应同一结果时先用 adopt 补录"
    elif state.get("review"):
        view["legacy_review"] = "旧版结论未逐段核对原文。接续时重读原始要求"
    if detail:
        view["brief"] = state.get("brief", {})
        view.update(
            source=state["source"],
            items={
                k: {f: v for f, v in row.items() if f not in ("observed", "misses")}
                for k, row in state["items"].items()
            },
        )
        for k in ("attempt", "review", "paused", "first"):
            if state.get(k):
                view[k] = state[k]
    check_view(state, view)
    return view


def normalized(path):
    return os.path.normcase(str(Path(path).resolve()))


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    try:
        return subprocess.check_output(
            ["git", *args], cwd=root, env=env, timeout=12, stderr=subprocess.DEVNULL
        ).decode("utf-8")
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise Stop("无法确认 Git 工作树，核对仓库根目录和 Git 环境。进度未改变") from exc


def common_dir(root):
    return normalized(
        git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\r\n")
    )


def project_keys(root):
    """Locate the repository and its current directories, including pre-init identities."""
    local = normalized(root)
    if not (root / ".git").exists():
        primary, *older = locations.keys(local)
        return primary, {local: local, **dict.fromkeys(older, local)}, None
    shared = common_dir(root)
    primary, *older = locations.keys(shared, "repo")
    paths = {
        normalized(row[9:])
        for row in git(root, "worktree", "list", "--porcelain", "-z").split("\0")
        if row.startswith("worktree ")
    }
    require(local in paths, "请核对所在工作树根目录")
    aliases = {"git:" + shared: None, **dict.fromkeys(older)}
    for path in sorted(paths):
        if (Path(path) / ".git").exists():
            # Older releases used only the path. A task started before git init
            # is stronger evidence, since it is bound to the same directory too.
            aliases[path] = path
            aliases.update(dict.fromkeys(locations.keys(path), path))
    return primary, aliases, shared


def stored_keys(db, primary, aliases, shared, local, job):
    keys = [primary, *aliases]
    rows = db.execute(
        "SELECT DISTINCT project FROM steps WHERE project IN ("
        + ",".join("?" * len(keys))
        + ")"
        + (" AND job=?" if job else ""),
        [*keys, job] if job else keys,
    )
    known = []
    for (project,) in rows:
        path = aliases.get(project)
        # A stale worktree registration may now refer to another repository.
        if path and path != local and common_dir(path) != shared:
            continue
        known.append(project)
    if job and len(known) > 1:
        # Only disjoint directory histories can be selected by their local path.
        # Even in the original folder, never choose between two records at that path.
        folders = [aliases.get(key) for key in known]
        require(
            None not in folders and len(set(folders)) == len(folders) and local in folders,
            "同名任务存在多份进度，请核对项目和工作树，不能自动合并或重复操作",
        )
        return [known[folders.index(local)]], False
    return known, True


def prepare(state, event):
    """Translate raw input once, preserving the reader’s selected check for replay."""
    event = requirements.capture(
        event, state is None, old=bool(state and state.get("_legacy_parts"))
    )
    if event.get("op") == "try" and "lesson_id" in event:
        try:
            event = dict(event)
            rule = lessons.selected(lessons.catalog(), event.pop("lesson_id"))
        except (ValueError, OSError) as exc:
            raise Stop(f"请重新查看经验目录。{exc}") from exc
        event = dict(event, lesson=rule)
    return event


def ledger(root, job=None, rev=None, event=None, history=False, paths=()):
    """One append per revision. Resolve the project at the CLI, never from a project file."""
    root = Path(root).resolve()
    require(root.is_dir(), "找不到项目目录")
    primary, aliases, shared = project_keys(root)
    local = normalized(root)
    if job is not None:
        token(job)
    write = rev is not None
    require(not history or (job and not write), "历史记录只供指定任务回读")
    # Authorization files may deliberately be readable but not writable.
    path = vcs.user_file("progress.sqlite3", directory="product-doctor-state")
    if write:
        require(isinstance(event, dict), "操作需要 JSON 对象")
        event = receipts(event, paths)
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
            db.create_function("product_doctor_schema", 0, lambda: history_rules.SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS steps (
                project TEXT, job TEXT, rev INTEGER, event TEXT NOT NULL,
                PRIMARY KEY(project,job,rev)) WITHOUT ROWID""")
        else:
            db.execute("BEGIN")
        origins, unique_job = stored_keys(db, primary, aliases, shared, local, job)
        if history:
            # Recovery must remain usable even if this version cannot replay a saved decision.
            require(origins, "没有该任务，请核对项目和名称")
            rows = db.execute(
                "SELECT rev,event FROM steps WHERE project=? AND job=? ORDER BY rev",
                (origins[0], job),
            )
            return [
                dict(rev=n, event=json.loads(data, object_pairs_hook=unique)) for n, data in rows
            ]
        if write:
            db.execute("""CREATE TABLE IF NOT EXISTS workdirs (
                project TEXT, job TEXT, last_dir TEXT, PRIMARY KEY (project,job)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS item_workdirs (
                project TEXT, job TEXT, item TEXT, last_dir TEXT,
                PRIMARY KEY (project,job,item)) WITHOUT ROWID""")
        locations, worktrees = {}, {}
        tables = migration.tables(db)
        if "workdirs" in tables:
            for origin in origins:
                for name, folder in db.execute(
                    "SELECT job,last_dir FROM workdirs WHERE project=?", (origin,)
                ):
                    locations[origin, name] = folder
        if "item_workdirs" in tables:
            for origin in origins:
                for name, item, folder in db.execute(
                    "SELECT job,item,last_dir FROM item_workdirs WHERE project=?", (origin,)
                ):
                    worktrees[origin, name, item] = folder
        tasks = {}
        sql = "SELECT DISTINCT job FROM steps WHERE project=?" + (" AND job=?" if job else "")
        for origin in origins:
            args = [origin, job] if job else [origin]
            for (name,) in db.execute(sql + " ORDER BY job", args):
                number, state, _, _ = migration.load(db, origin, name, "snapshots" in tables)
                tasks[origin, name] = number, state

        def view(origin, name, number, state):
            result = summary(
                name,
                number,
                state,
                detail=bool(job and not write),
                registered=write and event.get("op") == "try",
            )
            if origin != primary and not origin.startswith(("dir:", "repo:")):
                result["legacy_project"] = "旧记录只按目录定位，接续前核对是否为原项目"
            default = locations.get((origin, name), aliases.get(origin) or local)
            # Pauses and planning never transfer a request or its evidence.
            current_item = state.get("attempt", {}).get("id") or result.get("next")
            location = worktrees.get((origin, name, current_item), default)
            if location != local:
                result["other_worktree"] = location
            return result

        if not job:
            return [view(origin, name, *row) for (origin, name), row in tasks.items()]
        project = next(iter(origins), primary)
        current, state = tasks.get((project, job), (0, None))
        if write:
            require(rev == current, "进度已变或同名任务存在，请读回后再决定")
            event = prepare(state, event)
            data = json.dumps(dict(event, schema=history_rules.SCHEMA), ensure_ascii=False)
            if current:
                apply_checked(state, event)
            else:
                state = start(event)
            # Preserve the origin of existing work when a pre-Git job is adopted.
            location = locations.get((project, job), aliases.get(project) or local)
            if unique_job and project != primary:
                if "snapshots" in tables:
                    migration.move_snapshot(db, project, job, primary)
                for table in ("steps", "item_workdirs"):
                    db.execute(
                        f"UPDATE {table} SET project=? WHERE project=? AND job=?",
                        (primary, project, job),
                    )
                for (owner, name, item), folder in list(worktrees.items()):
                    if (owner, name) == (project, job):
                        worktrees[primary, job, item] = folder
                db.execute("DELETE FROM workdirs WHERE project=? AND job=?", (project, job))
                project = primary
            if event.get("op") == "try":
                location = local
                worktrees[project, job, event["id"]] = local
                db.execute(
                    "INSERT OR REPLACE INTO item_workdirs VALUES (?,?,?,?)",
                    (project, job, event["id"], local),
                )
            db.execute("INSERT OR REPLACE INTO workdirs VALUES (?,?,?)", (project, job, location))
            locations[project, job] = location
            current += 1
            db.execute("INSERT INTO steps VALUES (?,?,?,?)", (project, job, current, data))
        require(state is not None, "没有该任务，请核对项目和名称")
        return view(project, job, current, state)


def after_delivery(root):
    """Git verification is independent. No changes to state, permissions or the Git receipt."""
    try:
        for row in ledger(root):
            if row.get("historical_complete"):
                print(f"本地进度 {row['job']} · 仅有旧版结论，接续时复核。", file=sys.stderr)
            elif row["action"] == "blocked":
                print(
                    f"本地进度 {row['job']} · 受阻 · 仍有 {len(row['remaining'])} 项未验。"
                    "本次回执不代表全部完成，按原约定核对恢复条件。",
                    file=sys.stderr,
                )
            elif row["action"] not in ("deliver", "pause"):
                print(
                    f"本地进度 {row['job']} · {row['action']} · 待验 {len(row['remaining'])} 项。"
                    "仅在同一委托内按 progress.py 的决定接续。",
                    file=sys.stderr,
                )
    except (OSError, ValueError, sqlite3.Error, Stop, RecursionError):
        print("未能核对本地任务进度，请单独确认。GitHub 回执不受影响。", file=sys.stderr)


def request_text(paths):
    require(all(p.is_file() for p in paths), "--request 需要可读取的原始要求文件")
    return "\n".join(p.read_text(encoding="utf-8-sig") for p in paths)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("root", type=Path, help="项目目录。省略任务名时只读列出本项目任务")
    parser.add_argument("job", nargs="?", help="同一委托跨会话复用的短名")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--start", action="store_true", help="从标准输入读取初始验收清单")
    mode.add_argument("--at", type=int, help="仅当修订号仍相符时，从标准输入追加一个操作")
    mode.add_argument("--history", action="store_true", help="只读显示原约定及后续操作")
    parser.add_argument("--file", type=Path, action="append", help="实际交付文件，可重复指定")
    parser.add_argument("--brief", type=Path, help="独立整理的原始验收清单 JSON，仅与 --start 同用")
    parser.add_argument(
        "--request",
        type=Path,
        action="append",
        help="UTF-8 原始要求，可按时间顺序重复。仅记录各段摘要",
    )
    mode.add_argument(
        "--scan",
        action="store_true",
        help="只读原文并编号，不读取任何进度。来自 --request 或标准输入纯文本",
    )
    parser.add_argument(
        "--legacy-parts", action="store_true", help="沿用旧任务已登记的原文编号，仅用于 --scan"
    )
    args = parser.parse_args()
    try:
        require(not args.legacy_parts or args.scan, "--legacy-parts 仅用于读取旧段号")
        if args.scan:
            require(
                not (args.job or args.file or args.brief),
                "--scan 只读原要求，不要指定任务或交付物",
            )
            raw = (
                request_text(args.request)
                if args.request
                else sys.stdin.buffer.read().decode("utf-8-sig")
            )
            print(
                json.dumps(
                    dict(enumerate(requirements.parts(raw, old=args.legacy_parts), 1)),
                    ensure_ascii=False,
                )
            )
            return
        if args.history or args.start or args.at is not None:
            require(args.job, "此操作需要任务名")
        if args.at is not None:
            require(args.at > 0, "修订号须大于零")
        event, rev = None, args.at
        if args.start or rev is not None:
            if args.start:
                rev = 0
            event = json.loads(
                sys.stdin.buffer.read().decode("utf-8-sig"), object_pairs_hook=unique
            )
        if args.request:
            require(
                isinstance(event, dict) and "request" not in event,
                "请在一次写入中只提供一个原文来源",
            )
            event["request"] = request_text(args.request)
        if args.brief:
            require(
                args.start and isinstance(event, dict) and "brief" not in event,
                "仅在新任务开始时从一个来源提供 brief",
            )
            event["brief"] = json.loads(
                args.brief.read_text(encoding="utf-8-sig"), object_pairs_hook=unique
            )
        require(not args.file or args.at, "--file 只在记录通过或复核时使用")
        response = ledger(args.root, args.job, rev, event, args.history, args.file)
        print(json.dumps(response, ensure_ascii=False))
        return 0
    except Stop as exc:
        print(exc, file=sys.stderr)
    except (sqlite3.Error, OSError) as exc:
        code = getattr(exc, "sqlite_errorname", type(exc).__name__)
        print(
            f"进度读取或保存失败（{code}），核对用户目录 product-doctor-state、输入文件和权限。",
            file=sys.stderr,
        )
    except (ValueError, RecursionError):
        print("请核对 UTF-8 JSON 和本地记录，勿覆盖旧记录。", file=sys.stderr)
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
