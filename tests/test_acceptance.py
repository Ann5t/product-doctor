"""Regression tests exercise public operations and actual packaged CLI behavior."""

import contextlib
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from package_skill import NAME, build
from scripts import acceptance, progress as p


def plan(brief, **items):
    return dict(
        goal="交付离线工具",
        source="原始验收约定",
        request="交付离线工具",
        brief=brief,
        items=items,
    )


def trial(key, method="重启后核对", build="r2", **options):
    return dict(
        op="try",
        id=key,
        method=method,
        build=build,
        why="检查能否交付",
        yes="交付",
        no="先修复",
        **options,
    )


def event(key, op="pass", proof="关掉重开，结果一致", **extra):
    if op == "withdraw":
        extra["request"] = proof
    return dict(op=op, id=key, evidence=proof, **extra)


def finish(*keys, text="交付离线工具", parts=None, **results):
    audit = []
    for i, key in enumerate(keys):
        status, build = results.get(key, ("pass", "r2"))
        audit.append(
            dict(
                part=parts[i] if parts else min(i + 1, len(text.splitlines())),
                id=key,
                status=status,
                build=build,
                seen=f"入口 {key} 第 {i + 1} 项实测",
            )
        )
        if key in keys[:i]:
            audit[-1]["shared"] = "同一承诺及其撤回"
    return dict(op="finish", request=text, audit=audit)


def old_finish(*keys):
    return dict(op="finish", checked=list(keys), evidence="与原约定和最终产物逐项比对")


def addition(key, origin, **fields):
    if origin == "request":
        fields["request"] = "补充原要求"
    return dict(
        op="add",
        id=key,
        origin=origin,
        item=dict(kind="core", accept="验证续写"),
        source="交付前发现续写遗漏",
        **fields,
    )


class AcceptanceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.root, self.home = root / "app", root / "profile"
        self.root.mkdir()
        env = patch.dict(os.environ, CODEX_HOME=str(self.home), PYTHONUTF8="1")
        env.start()
        self.addCleanup(env.stop)
        self.rev = 0

    def send(self, *events, **options):
        for e in events:
            view = p.ledger(self.root, "work", self.rev, e, **options)
            self.rev = view["rev"]
        return view

    def reject(self, e, **kw):
        with self.assertRaises(p.Stop):
            self.send(e, **kw)
        if self.rev:
            self.assertEqual(p.ledger(self.root, "work")["rev"], self.rev)

    def test_origin_can_restore_a_promise_missing_from_both_lists(self):
        self.reject(
            dict(goal="目标", source="来源", items={"zip": dict(kind="core", accept="下载")})
        )
        self.reject(plan({"install": "本机升级"}, install={"kind": "idea"}))
        self.reject(plan({"install": "本机升级"}, install={"accept": "只下载"}))
        self.send(
            plan({"download": "公开下载", "local": "本机启用"}, download={"kind": "core"}),
            trial("download"),
            event("download"),
        )
        self.reject(finish("download"))
        self.assertEqual(p.ledger(self.root, "work")["next"], "local")
        self.send(trial("local"), event("local"))
        self.reject(finish("download"))
        self.assertTrue(self.send(finish("local", "download"))["complete"])

    def test_original_request_identifies_a_gap_neither_list_contains(self):
        request = "发布更新。启用本机版本"
        start = dict(plan({"get": "可以下载"}), request=request)
        self.reject(dict(start, anchors=["copied"]))
        self.send(start, trial("get"), event("get"))
        download = dict(id="get", part=1, status="pass", build="r2", seen="已下载 r2")
        check = dict(op="finish", request=request, audit=[download])
        self.reject(old_finish("get"))
        self.reject(check)
        self.reject(dict(check, request="发布更新"))
        self.reject(dict(check, audit=[download, dict(download, part=2, seen="访客下载成功")]))
        self.reject(dict(check, audit=[download, dict(download, part=2, shared="同一内容")]))
        self.send(
            addition("local", "gap", affects=[], reason="安装不影响已发布文件"),
            trial("local"),
            event("local", proof="重开本机版本 r2"),
        )
        installed = dict(id="local", part=2, status="pass", build="r2", seen="新会话加载了 r2")
        self.reject(dict(check, audit=[download, dict(installed, build="r1")]))
        self.assertTrue(self.send(dict(check, audit=[download, installed]))["complete"])
        raw = p.ledger(self.root, "work", history=True)
        self.assertEqual(len(raw), self.rev)
        self.assertTrue(all("request" not in step["event"] for step in raw))
        self.assertNotIn(request, json.dumps(raw, ensure_ascii=False))
        with patch.object(p.requirements, "verify", side_effect=p.Stop("无法重放")):
            with self.assertRaises(p.Stop):
                p.ledger(self.root, "work")
            self.assertEqual(p.ledger(self.root, "work", history=True), raw)

    def test_old_numbering_survives_an_upgrade_without_splitting_new_requests(self):
        raw = "备份和同步并更新本机。"
        original = dict(plan({"a": "备份", "b": "同步", "c": "安装"}), request=raw)
        entry = p.requirements.capture(original, True, old=True)
        entry.pop("literal")
        self.assertEqual(len(entry["anchors"]), 3)
        self.assertEqual(p.requirements.parts(raw), [raw[:-1]])
        self.seed_legacy([self.root], [dict(entry, schema=16)])
        view = p.ledger(self.root, "work")
        self.assertEqual(view["bindings"], dict(a=[1], b=[2], c=[3]))
        self.assertIn("legacy_parts", view)
        self.send(event("a", "withdraw", raw + "全部取消。", part=4, also={"b": 4, "c": 4}))
        prior = p.ledger(self.root, "work")
        self.assertEqual(set(prior["withdrawn"]), set("abc"))
        self.assertEqual(prior["bindings"], dict(a=[1, 4], b=[2, 4], c=[3, 4]))

    def test_one_source_location_can_hold_multiple_explicit_obligations(self):
        request = "发布更新并启用本机版本"
        self.assertEqual(p.requirements.parts(request), [request])
        self.send(dict(plan({"get": "可以下载", "local": "启用本机"}), request=request))
        self.send(trial("get"), event("get"))
        download = dict(id="get", part=1, status="pass", build="r2", seen="已下载 r2")
        check = dict(op="finish", request=request, audit=[download])
        self.reject(check)
        self.send(trial("local"), event("local"))
        self.reject(check)
        self.reject(dict(check, request="发布更新"))
        checked = dict(check, audit=[download, dict(download, id="local", seen="本机读取新版")])
        self.assertTrue(self.send(checked)["complete"])

    def test_recheck_includes_late_instructions_and_withdrawals(self):
        self.send(
            plan({"one": "打开"}),
            addition("two", "request"),
            event("one", "withdraw", "取消首项"),
            trial("two"),
            event("two"),
        )
        proof = dict(id="one", part=1, status="withdraw", seen="保留原入口")
        second = dict(id="two", part=2, status="pass", seen="新版启用", build="r2")
        closing = dict(op="finish", request="交付离线工具\n补充原要求", audit=[proof, second])
        self.reject(closing)
        cancelled = dict(proof, part=3, seen="按变更取消替换", shared="撤回的就是第一项")
        full = dict(
            closing, request=closing["request"] + "\n取消首项", audit=[proof, second, cancelled]
        )
        self.reject(dict(full, request="补充原要求\n交付离线工具\n取消首项"))
        self.assertTrue(self.send(full)["complete"])

    def test_one_correction_can_withdraw_and_replace_without_duplicating_the_source(self):
        change = "取消旧入口。换成导出。"
        self.send(plan({"old": "旧入口"}))
        withdraw = dict(op="withdraw", id="old", evidence="用户撤销", request=change)
        self.reject(withdraw)  # Multiple locations need a decision from the reader.
        self.send(dict(withdraw, part=2))
        view = self.send(
            dict(
                op="add",
                id="new",
                origin="request",
                source="新要求",
                item={"accept": "导出"},
                request=change,
                part=3,
            )
        )
        self.assertEqual((view["next"], view["request_parts"]), ("new", 3))
        self.assertEqual(p.ledger(self.root, "work")["items"]["new"]["kind"], "must")
        self.send(trial("new"), event("new"))
        self.assertTrue(
            self.send(
                dict(
                    op="finish",
                    request="交付离线工具。" + change,
                    audit=[
                        dict(part=1, id="old", status="withdraw", seen="无需原入口"),
                        dict(
                            part=2,
                            id="old",
                            status="withdraw",
                            seen="核实撤回",
                            shared="两段指同一入口",
                        ),
                        dict(part=3, id="new", status="pass", seen="导出有完整内容", build="r2"),
                    ],
                )
            )["complete"]
        )

    def test_upgrade_recovers_a_request_lost_before_detachment(self):
        # Actual old-format records. The new CLI cannot create this history.
        def digest(text):
            return hashlib.sha256(text.encode()).hexdigest()

        original = dict(
            goal="发版",
            source="约定",
            brief={"qa": "报告", "ship": "发布"},
            anchors=[digest("报告"), digest("发布")],
            items={"ship": {"needs": ["qa"], "output": "result"}},
        )
        records = [
            original,
            trial("qa"),
            event("qa"),
            trial("ship", "提交发布"),
            dict(op="withdraw", id="qa", anchors=[digest("取消报告")], evidence="撤回"),
            event("ship", "detach", "取消审批", parent="qa"),
        ]
        self.seed_legacy([self.root], records)
        old = p.ledger(self.root, "work", history=True)
        pending = p.ledger(self.root, "work")
        self.assertTrue(pending["confirm_effect"])
        self.assertEqual((pending["action"], pending["next"]), ("inspect", "ship"))
        self.reject(trial("ship", "新渠道发布"))
        self.send(event("ship", "progress", "版本页已有附件", effect="done"))
        self.reject(trial("ship", "提交发布", verify=True))
        self.send(trial("ship", "查远端附件", verify=True), event("ship"))
        self.assertEqual(p.ledger(self.root, "work", history=True)[: len(old)], old)

    def test_prior_brief_stays_readable_but_new_closures_require_the_source(self):
        old = dict(goal="旧任务", source="原有需求", brief={"run": "启动"})
        self.seed_legacy([self.root], [old, trial("run"), event("run"), old_finish("run")])
        self.assertIn("legacy_review", p.ledger(self.root, "work"))
        self.send(
            event("run", "reopen", "需要复查"),
            trial("run", "实际重开"),
            event("run", proof="新版重开正常"),
        )
        self.reject(old_finish("run"))
        self.assertTrue(self.send(finish("run", text="启动"))["complete"])
        self.assertNotIn("legacy_review", p.ledger(self.root, "work"))

    def test_approval_orders_work_without_dividing_the_release(self):
        self.send(
            plan({"ok": "取得批准", "shop": "商店", "site": "官网", "guide": "独立手册"},
                 shop={"output": "result", "after": ["ok"]},
                 site={"output": "result", "after": ["ok"]},
                 guide={"output": "result", "line": "guide", "after": ["ok"]}),
            trial("ok"), event("ok"), trial("shop", mode="read"), event("shop"),
        )
        self.reject(trial("site", mode="read", build="v3"))
        self.send(trial("site", mode="read"), event("site"),
                  trial("guide", mode="read", build="v3"), event("guide"))
        self.assertTrue(self.send(finish("ok", "shop", "site", "guide",
                                         guide=("pass", "v3")))["complete"])

    def test_same_version_for_dependencies_different_order_only_allowed(self):
        self.send(
            plan(
                {"edit": "断网保留草稿", "get": "取得对应的包", "report": "独立报表"},
                get={"needs": ["edit"], "output": "result"},
                report={"after": ["get"]},
            ),
            trial("edit"),
            event("edit"),
        )
        self.reject(trial("get", build="r1"))
        self.reject(trial("get", build="R2"))
        self.reject({k: v for k, v in trial("get").items() if k != "build"})
        self.send(trial("get"), event("get"), trial("report", build="docs"), event("report"))
        self.assertTrue(
            self.send(finish("get", "edit", "report", report=("pass", "docs")))["complete"]
        )

    def test_gap_and_request_reopen_previous_output_without_redoing_independent_work(self):
        self.send(
            plan({"doc": "单独的旧版帮助", "bundle": "交付安装包"}, bundle={"output": "result"}),
            trial("doc"),
            event("doc"),
            trial("bundle", build="r1"),
            event("bundle"),
            finish("doc", "bundle", bundle=("pass", "r1")),
        )
        for origin, build_id in [("gap", "r2"), ("request", "r3")]:
            r = self.send(addition(origin, origin), trial(origin, build=build_id), event(origin))
            self.assertEqual(r["remaining"], ["bundle"])
            self.reject(finish("doc", "bundle", origin))
            self.reject(trial("bundle", build="r1"))
            if origin == "request":
                # r2 evidence for the previous gap cannot substantiate r3.
                self.reject(trial("bundle", build=build_id))
                self.send(
                    event("gap", "reopen", "目标升级"),
                    trial("gap", build=build_id),
                    event("gap", proof="r3 续写仍可用"),
                )
            self.send(
                trial("bundle", build=build_id), event("bundle", proof=build_id + " 实际安装成功")
            )
        self.assertTrue(
            self.send(
                finish(
                    "doc",
                    "request",
                    "bundle",
                    "gap",
                    text="交付离线工具\n补充原要求",
                    parts=[1, 2, 1, 1],
                    request=("pass", "r3"),
                    bundle=("pass", "r3"),
                    gap=("pass", "r3"),
                )
            )["complete"]
        )

    def test_unmarked_output_needs_explicit_impact_assessment(self):
        self.send(plan({"package": "首次交付"}), trial("package"), event("package"))
        e = addition("later", "gap")
        self.reject(e)
        self.reject(dict(e, affects=[]))
        self.assertEqual(
            self.send(dict(e, affects=["package"], reason="修改同一包"))["next"], "later"
        )

    def test_cancel_drops_private_defects_and_restores_them_if_reopened(self):
        self.send(
            plan({"pdf": "整份导出", "help": "离线帮助"}),
            addition("last", "bug", parent="pdf"),
            addition("font", "bug", parent="last"),
        )
        r = self.send(event("pdf", "withdraw", "用户取消 PDF"))
        self.assertEqual(r["remaining"], ["help"])
        self.assertEqual(
            self.send(event("pdf", "reopen", "用户恢复 PDF", request="恢复 PDF 功能"))["next"],
            "font",
        )

    def test_shared_defect_remains_and_withdrawal_is_not_a_pass(self):
        self.send(
            plan(
                {"pdf": "整份导出", "check": "核验导出", "help": "帮助"}, check={"needs": ["pdf"]}
            ),
            addition("font", "bug", parent="pdf"),
            dict(
                addition("editor", "request"),
                item=dict(kind="core", accept="编辑器", needs=["font"]),
            ),
        )
        self.assertEqual(self.send(event("pdf", "withdraw", "撤回导出"))["next"], "font")
        self.send(
            trial("font"),
            event("font"),
            trial("editor"),
            event("editor"),
            trial("help"),
            event("help"),
        )
        self.reject(trial("check"))
        self.assertEqual(
            self.send(
                finish(
                    "font",
                    "editor",
                    "pdf",
                    "check",
                    "help",
                    "pdf",
                    parts=[1, 2, 1, 1, 1, 3],
                    text="交付离线工具\n补充原要求\n撤回导出",
                    pdf=("withdraw", None),
                    check=("waiting", None),
                )
            )["action"],
            "blocked",
        )

    def test_file_is_checked_again_at_finish_from_the_zip(self):
        with ZipFile(build(self.home)) as z:
            z.extractall(self.home)
        cli = self.home / NAME / "scripts/progress.py"
        sample = self.root / "交付.bin"

        def call(e, *, ok=True, files=()):
            word = ["--start"] if self.rev == 0 else ["--at", str(self.rev)]
            r = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(cli),
                    str(self.root),
                    "work",
                    *word,
                    *(v for f in files for v in ("--file", str(f))),
                ],
                input=json.dumps(e),
                text=True,
                encoding="utf8",
                capture_output=True,
            )
            self.assertEqual(r.returncode, 0 if ok else 2, r.stderr)
            if ok:
                view = json.loads(r.stdout)
                self.rev = view["rev"]
                return view

        call(plan({"zip": "交付压缩包"}, zip={"output": "file"}))
        call(trial("zip"))
        call(event("zip"), ok=False)
        sample.write_bytes(b"v2")
        done = event("zip", applied="用独立工具重开并与原清单逐项核对")
        call(done, files=[sample])
        call(finish("zip"), ok=False)
        sample.write_bytes(b"v1")
        call(finish("zip"), files=[sample], ok=False)
        sample.write_bytes(b"v2")
        self.assertTrue(call(finish("zip"), files=[sample])["complete"])
        self.assertNotIn(
            str(sample), json.dumps(p.ledger(self.root, "work", history=True), ensure_ascii=False)
        )

    def test_risk_guides_recommendation_but_does_not_reserve_the_queue(self):
        s = plan(
            {"badge": "显示标签", "read": "分析损坏页", "restore": "找回丢失内容"},
            restore={"kind": "risk", "needs": ["read"]},
        )
        self.assertEqual(self.send(s)["next"], "read")
        r = self.send(trial("read", "直接重启"), event("read", "stalled", "没读到损坏页"))
        self.assertEqual((r["action"], r["next"]), ("change", "read"))
        self.assertCountEqual(r["available"], ["read", "badge"])
        self.reject(trial("restore"))
        self.send(dict(op="try", id="badge", method="查看标签"), event("badge", "progress", "已显示"))
        self.assertEqual(
            self.send(event("read", "block", "原设备未接入", resume="接入"))["next"], "badge"
        )

    def test_new_evidence_can_change_order_but_not_user_priority_or_dependencies(self):
        self.send(plan({"large": "导入", "small": "预览", "dep": "保存"}, dep={"needs": ["large"]}))
        self.reject(trial("dep", instead="优先保存"))
        self.assertEqual(
            self.send(trial("small", instead="预览首行能识别列错位，节省整表导入"))["next"], "small"
        )
        self.send(
            event("small", "progress", "已定位编码差异"),
            event("large", "first", "用户要求优先导入"),
        )
        self.reject(trial("small", instead="更省时间"))

    def test_interrupted_local_index_is_never_a_remote_submission(self):
        self.send(plan({"index": "建立本地索引", "site": "发布站点"},
                       site={"output": "result", "needs": ["index"]}))
        for _ in range(2):
            self.send(trial("index"), event("index", "block", "掉电", resume="通电"),
                      event("index", "reopen", "已通电"))
            self.reject(trial("index"))
            view = self.send(event("index", "progress", "进程未启动", effect="absent"))
            self.assertNotIn("exhausted_methods", view)
        self.send(trial("index"), event("index", "block", "再次掉电", resume="通电"),
                  event("index", "reopen", "已接入"))
        view = self.send(event("index", "progress", "日志显示生成成功", effect="done"))
        self.assertTrue(view["local_retry"])
        self.assertNotIn("verify_only", view)
        self.send(trial("index", "查询索引", verify=True), event("index", proof="检索成功"),
                  event("index", "reopen", "本地缓存已清空"))
        self.reject(trial("index", mode="submit"))
        self.send(trial("index"), event("index", proof="重建后再次检索成功"))
        self.send(trial("site"), event("site", proof="已上线"), event("site", "reopen"))
        self.reject(trial("site", "改换渠道重发"))

    def test_ordinary_retry_can_keep_name_after_environment_fix(self):
        self.send(
            plan({"save": "草稿恢复"}),
            trial("save", "重启应用检查草稿"),
            event("save", "stalled", "没有新线索"),
        )
        for method in ("重启应用检查草稿", "重启应用，检查草稿", "检查草稿（重启应用）"):
            self.send(trial("save", method), event("save", "stalled", "环境未恢复"))
        self.reject(dict(trial("save", "断网再查"), yes="核对草稿", no="核对，草稿。"))
        self.send(trial("save", "先断网再重启"), event("save", "stalled", "缺少网络"))
        self.send(trial("save", "重启应用检查草稿", build="r3"))

    def test_unrelated_fix_keeps_block_and_readback_does_not_hide_it(self):
        self.send(
            plan({"phone": "设备通知接收"}),
            event("phone", "block", "没有目标设备", resume="连接后实测"),
            addition("param", "bug", parent="phone"),
            trial("param"),
            event("param"),
        )
        self.assertEqual(p.ledger(self.root, "work")["items"]["phone"]["resume"], "连接后实测")
        # Correct rule, incorrect argument. Neither a write nor a later read may claim delivery.
        choose = acceptance.policy.choose

        def wrong_input(**facts):
            return choose(**dict(facts, unfinished=False))

        with patch.object(acceptance.policy, "choose", wrong_input):
            self.reject(finish("param", "phone", phone=("block", None)))
        self.assertEqual(
            self.send(finish("param", "phone", phone=("block", None)))["action"],
            "blocked",
        )
        with patch.object(acceptance.policy, "choose", wrong_input):
            with self.assertRaises(p.Stop):
                p.ledger(self.root, "work")
            self.assertEqual(len(p.ledger(self.root, "work", history=True)), self.rev)
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            p.after_delivery(self.root)
        self.assertIn("受阻", out.getvalue())
        self.assertNotIn("连接后实测", out.getvalue())
        self.assertEqual(self.send(event("phone", "reopen", "接入测试设备"))["next"], "phone")

    def test_cancelled_prerequisite_needs_explicit_resolution(self):
        self.send(
            plan({"in": "输入", "use": "使用"}, use={"needs": ["in"]}),
            event("in", "withdraw", "原输入撤回"),
        )
        self.reject(trial("use"))
        self.assertEqual(
            self.send(event("use", "detach", "用户要求改用内置样例", parent="in"))["next"], "use"
        )
        self.send(trial("use"), event("use"))
        self.assertTrue(
            self.send(
                finish(
                    "use",
                    "in",
                    "in",
                    parts=[1, 1, 2],
                    text="交付离线工具\n原输入撤回",
                    **{"in": ("withdraw", None)},
                )
            )["complete"]
        )

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        result = subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
            cwd=self.root,
            env=env,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def new_worktree(self):
        self.git("init", "-q")
        self.git("commit", "--allow-empty", "-m", "placeholder")
        linked = self.root.parent / "另一个工作树"
        self.git("worktree", "add", "--detach", str(linked))
        return linked

    def seed_legacy(self, roots, records=None):
        folder = self.home / "product-doctor-state"
        folder.mkdir(parents=True)
        events = records or [
            dict(
                goal="旧任务", source="原始清单", items={"run": {"accept": "启动", "kind": "core"}}
            ),
            trial("run"),
            event("run"),
            old_finish("run"),
        ]
        with contextlib.closing(sqlite3.connect(folder / "progress.sqlite3")) as db, db:
            db.execute(
                "CREATE TABLE steps(project,job,rev,event,PRIMARY KEY(project,job,rev)) WITHOUT ROWID"
            )
            for root in roots:
                for n, e in enumerate(events, 1):
                    db.execute(
                        "INSERT INTO steps VALUES (?,?,?,?)",
                        (os.path.normcase(str(root.resolve())), "work", n, json.dumps(e)),
                    )
        self.rev = len(events)

    def test_read_legacy_from_another_root_and_adopt_with_missing_obligation(self):
        linked = self.new_worktree()
        self.seed_legacy([linked])
        prev = p.ledger(self.root, "work")
        self.assertEqual(prev["rev"], 4)
        self.assertFalse(prev["complete"])
        self.assertTrue(prev["historical_complete"])
        self.assertEqual(prev["action"], "review")
        self.assertTrue(prev["other_worktree"])
        self.assertTrue(prev["legacy"])
        self.reject(trial("run"))
        self.reject(dict(op="adopt", brief={"local": "升级"}))
        r = self.send(
            dict(
                op="adopt",
                brief={"run": "启动", "local": "升级"},
                affects=[],
                reason="只需本机更新，原包不变",
            )
        )
        self.assertEqual(r["next"], "local")
        self.assertEqual(len(p.ledger(linked, "work", history=True)), 5)
        self.assertNotIn("legacy", p.ledger(linked, "work"))
        self.assertEqual(p.ledger(linked, "work")["rev"], 5)

    def test_old_jobs_with_same_name_do_not_merge(self):
        linked = self.new_worktree()
        other = linked.parent / "third"
        self.git("worktree", "add", "--detach", str(other))
        self.seed_legacy([self.root, linked])
        self.assertEqual(len(p.ledger(other)), 2)
        with self.assertRaises(p.Stop):
            p.ledger(other, "work")
        self.send(dict(op="adopt", brief={"run": "启动"}))
        self.assertEqual(p.ledger(self.root, "work")["rev"], 5)
        self.assertEqual(p.ledger(linked, "work")["rev"], 4)

    def test_task_metadata_does_not_move_a_pending_request_or_delivery(self):
        linked = self.new_worktree()
        path = self.root / "Tool.zip"
        path.write_bytes(b"verified output")
        origin = p.normalized(self.root)
        self.send(plan({"bundle": "成品文件"}, bundle={"output": "file"}), trial("bundle"))
        for op in ("pause", "resume"):
            v = p.ledger(linked, "work", self.rev, dict(op=op, evidence="用户确认"))
            self.rev = v["rev"]
            self.assertEqual(v["other_worktree"], origin)
        self.send(event("bundle", applied="在原工作树核对交付的文件"), paths=[path])
        self.send(finish("bundle"), paths=[path])
        self.assertFalse((linked / path.name).exists())
        view = p.ledger(
            linked,
            "work",
            self.rev,
            dict(op="add", id="maybe", origin="idea", item={"accept": "以后做"}, source="备选"),
        )
        self.assertEqual(view["other_worktree"], origin)
        self.assertTrue(view["complete"])
        self.assertEqual(p.ledger(linked, "work")["other_worktree"], origin)
        self.assertNotIn("other_worktree", p.ledger(self.root, "work"))

    def test_receipt_recovery_carries_its_original_worktree_across_other_work(self):
        linked = self.new_worktree()
        self.send(
            plan({"ship": "上传", "other": "其他检查"}, ship={"output": "result"}),
            trial("ship"),
            event("ship", "withdraw", "取消上传"),
        )
        p.ledger(linked, "work", self.rev, trial("other", mode="read"))
        result = p.ledger(linked, "work", self.rev + 1, event("other"))
        self.assertEqual(result["next"], "ship")
        self.assertEqual(result["other_worktree"], p.normalized(self.root))
        self.assertNotIn("other_worktree", p.ledger(self.root, "work"))

    def test_worktree_resume_rejects_stale_writer_and_does_not_pool_clones(self):
        linked = self.new_worktree()
        self.send(plan({"zip": "打包"}), trial("zip"))
        self.assertEqual(p.ledger(linked, "work")["action"], "inspect")
        self.assertEqual(p.ledger(linked, "work", 2, event("zip"))["action"], "review")
        with self.assertRaises(p.Stop):
            p.ledger(self.root, "work", 2, event("zip"))
        self.assertEqual(p.ledger(self.root, "work")["rev"], 3)
        clone = linked.parent / "clone"
        self.git("clone", "--no-local", str(self.root), str(clone))
        self.assertEqual(p.ledger(clone), [])
        self.assertFalse(any(clone.glob("*.sqlite3")))

    def test_replacement_uses_a_shared_location_but_never_the_withdrawn_identity(self):
        raw = "发布报告。发送链接。"
        change = "撤回前两项改交本地压缩包。"
        self.send(dict(plan({"post": "发布报告", "send": "发送链接"}), request=raw))
        self.send(event("post", "withdraw", change, part=3, also={"send": 3}))
        add = dict(
            op="add",
            id="local",
            origin="request",
            part=3,
            request=change,
            source="同条消息的替换要求",
            item=dict(accept="本地压缩包", output="file", expected_files=1),
            affects=[],
            reason="单独交付到本机",
        )
        self.reject(dict(add, item=dict(accept="发送链接")))
        self.assertEqual(self.send(add)["next"], "local")
        path = self.root / "export.zip"
        with ZipFile(path, "w") as out:
            out.writestr("page.txt", "offline")
        self.send(trial("local", mode="read"))
        self.send(event("local"), paths=[path])
        audit = [
            dict(part=n, id=k, status="withdraw", seen=f"取消记录 {n} {k}", shared="同批撤回")
            for n, k in ((1, "post"), (2, "send"), (3, "post"), (3, "send"))
        ]
        end = dict(op="finish", request=raw + change, audit=audit)
        self.reject(end, paths=[path])
        audit.append(
            dict(part=3, id="local", status="pass", build="r2", seen="本地打开后读到了页面")
        )
        self.assertTrue(self.send(end, paths=[path])["complete"])

    def test_mixed_decisions_are_validated_as_a_set_before_the_first_write(self):
        raw = "开放报名。寄出门票。更新指引。制作预览。"
        self.send(
            dict(
                plan(
                    {"go": "报名", "send": "门票", "guide": "指引", "preview": "预览"},
                    go={"output": "result"},
                    send={"output": "result"},
                ),
                request=raw,
            )
        )
        update = "取消报名。门票和指引照常。预览也取消。"
        choices = {"send": 6, "guide": 6}
        event1 = event("go", "withdraw", update, part=5, restates=choices, also={"preview": 7})
        self.reject(dict(event1, restates=dict(choices, preview=6)))
        self.reject(dict(event1, restates=dict(choices, ghost=6)))
        self.assertEqual(p.ledger(self.root, "work")["rev"], 1)
        saved = self.send(event1)
        self.assertEqual(saved["rev"], 2)
        self.assertEqual(set(saved["withdrawn"]), {"go", "preview"})
        self.assertEqual(
            saved["bindings"], dict(go=[1, 5], send=[2, 6], guide=[3, 6], preview=[4, 7])
        )
        self.assertEqual(p.ledger(self.root, "work")["next"], "send")
        self.reject(trial("go", mode="submit"))
        self.reject(event("preview", "reopen", request="全部恢复。", part=8, also={"guide": 8}))
        self.assertEqual(p.ledger(self.root, "work")["rev"], 2)
        saved = self.send(event("preview", "reopen", request="全部恢复。", part=8, also={"go": 8}))
        self.assertFalse(saved.get("withdrawn"))

    def test_repeated_condition_refers_to_the_previous_owner_and_new_position(self):
        raw = "上传压缩包。更新本机。"
        self.send(
            dict(plan({"a": "上传压缩包", "b": "更新本机"}, a={"output": "result"}), request=raw)
        )
        for i, words in enumerate(("更新本机。", "继续更新本机。", "继续更新本机。")):
            if i:
                raw += "上传压缩包。"
                self.send(event("a", "reopen", "恢复原事项", request=raw))
            part = 3 + 3 * i
            text = raw + "取消上传。"
            self.reject(
                event("a", "withdraw", text + "上传压缩包。", part=part, restates={"b": part + 1})
            )
            self.reject(event("a", "withdraw", text + words, part=part, restates={"b": 2}))
            raw = text + words
            view = self.send(event("a", "withdraw", raw, part=part, restates={"b": part + 1}))
            self.assertEqual(view["withdrawn"], ["a"])
            self.assertEqual(view["next"], "b")
            self.assertEqual(view["bindings"]["b"][-1], part + 1)
            self.assertNotIn("unbound_parts", view)

    def test_restored_repair_keeps_its_block_until_the_receipt_can_be_checked(self):
        view = self.send(
            plan({"b": "文稿", "a": "发布"}),
            event("a", "first", "先看发布"),
            dict(
                op="add",
                id="fix",
                origin="bug",
                parent="a",
                source="修复发布",
                item={"accept": "修复上传", "output": "result"},
            ),
            trial("fix", build="r1"),
            event("a", "withdraw", "取消发布"),
            event("fix", "block", "查不到原回执", resume="重新联网"),
            event("a", "reopen", "继续处理", request="恢复发布"),
        )
        self.assertEqual(view["next"], "b")
        self.assertEqual(view["blocked"], ["fix"])
        self.assertIsNone(view["alternative"])
        self.reject(trial("fix", build="r1"))
        self.assertEqual(self.send(trial("b"), event("b"))["action"], "review")
        row = p.ledger(self.root, "work")["items"]["fix"]
        self.assertEqual(
            (row["state"], row["resume"], row["evidence"]), ("block", "重新联网", "查不到原回执")
        )
        view = self.send(event("fix", "reopen", "重新联网"))
        self.assertTrue(view["confirm_effect"])
        self.reject(trial("fix", build="r1"))
        self.send(event("fix", "progress", "已查到 r1 回执", effect="done"))
        self.send(trial("fix", method="回读结果", build="r1", verify=True), event("fix"))
        self.assertEqual(self.send(trial("a", build="r1"), event("a"))["action"], "review")

    def test_one_clause_replacement_waits_for_an_unrelated_operation(self):
        clause = "旧说明改成操作指南"
        view = self.send(
            dict(
                plan({"b": "上传", "a": "旧说明"}, b={"output": "result"}), request="上传。旧说明。"
            ),
            trial("b"),
            event("a", "withdraw", clause, part=3),
        )
        self.assertEqual((view["action"], view["next"]), ("inspect", "b"))
        extra = dict(
            op="add",
            id="guide",
            origin="request",
            source="用户更正",
            request=clause,
            part=3,
            item={"accept": "操作指南"},
            affects=[],
            reason="上传和说明相互独立",
        )
        self.reject(extra)
        self.send(event("b", "progress", "已收到上传回执", effect="done"))
        self.reject(dict(extra, part=1))
        view = self.send(extra)
        self.assertEqual(view["bindings"]["guide"], [3])
        self.assertEqual(view["bindings"]["a"], [2, 3])
        self.assertEqual(view["request_parts"], 3)
        self.send(
            trial("b", method="按地址回读", verify=True), event("b"), trial("guide"), event("guide")
        )
        self.assertTrue(
            self.send(
                finish(
                    "b",
                    "a",
                    "a",
                    "guide",
                    text="上传。旧说明。" + clause,
                    parts=[1, 2, 3, 3],
                    a=("withdraw", None),
                )
            )["complete"]
        )

    def test_repeated_absence_is_recorded_without_scheduling_the_same_retry(self):
        self.send(plan({"ship": "上传", "local": "文稿"}, ship={"output": "result"}))
        send = trial("ship")
        absent = event("ship", "progress", "服务拒绝，确定没有入队", effect="absent")
        self.assertEqual(self.send(send, absent)["next"], "ship")
        self.assertEqual(self.send(send, absent)["next"], "local")
        row = p.ledger(self.root, "work")["items"]["ship"]
        self.assertEqual(row["last_effect"]["effect"], "absent")
        self.assertEqual(row["state"], "stalled")
        self.assertEqual(self.send(trial("local"), event("local"))["action"], "change")
        self.reject(send)
        self.send(trial("ship", method="用接收方支持的另一种格式提交"), event("ship"))
        self.assertTrue(self.send(finish("ship", "local"))["complete"])

    def test_reopened_prerequisite_uses_the_remaining_build_evidence(self):
        self.send(
            plan({"draft": "准备", "ship": "发出"}, ship={"needs": ["draft"], "output": "result"}),
            trial("draft", build="r2"),
            event("draft"),
            trial("ship"),
            event("ship"),
            dict(
                op="add",
                id="fix",
                origin="bug",
                parent="ship",
                source="不一致",
                item={"accept": "补齐文件", "output": "result"},
            ),
            trial("fix", build="r1"),
        )
        view = self.send(event("fix"))
        self.assertEqual(view["next_step"], dict(op="reopen", id="fix"))
        view = self.send(event("fix", "reopen", "交付目标是 r2"))
        self.assertEqual(view["next_step"], dict(op="try", id="fix", build="r2"))
        self.send(dict(trial("fix"), **view["next_step"]), event("fix"))
        view = p.ledger(self.root, "work")
        self.assertTrue(view["next_step"]["verify"])
        self.assertEqual(
            self.send(
                dict(trial("ship", method="从公开入口复核"), **view["next_step"]), event("ship")
            )["action"],
            "review",
        )

    def test_legacy_reinstatement_is_not_evidence_that_an_outage_ended(self):
        events = [
            plan({"send": "上传"}, send={"output": "result"}),
            event("send", "block", "传输服务未开通", resume="重新联网"),
            event("send", "withdraw", "取消上传"),
            event("send", "reopen", "恢复范围", request="恢复上传"),
        ]
        history = [dict(p.requirements.capture(e, i == 0), schema=15) for i, e in enumerate(events)]
        self.seed_legacy([self.root], history)
        self.assertEqual(p.ledger(self.root, "work")["blocked"], ["send"])
        self.reject(trial("send"))
        self.send(event("send", "reopen", "已恢复连接"), trial("send"), event("send"))
        current = p.ledger(self.root, "work", history=True)
        self.assertEqual([row["event"] for row in current[:4]], history)
        self.assertEqual(p.ledger(self.root, "work")["action"], "review")

    def test_restoring_scope_does_not_clear_an_unrelated_blocker(self):
        self.send(
            plan({"send": "上传", "other": "整理文稿"}, send={"output": "result"}),
            event("send", "block", "账户未开通", resume="开通账户后核对"),
            event("send", "withdraw", "取消上传"),
        )
        v = self.send(event("send", "reopen", "用户仍要文件", request="恢复上传"))
        self.assertEqual(v["blocked"], ["send"])
        self.assertEqual(v["next"], "other")
        self.assertIsNone(v["alternative"])
        self.assertEqual(p.ledger(self.root, "work")["items"]["send"]["resume"], "开通账户后核对")
        self.reject(trial("send", instead="先上传"))
        self.send(trial("other"), event("other"))
        self.assertEqual(self.send(event("send", "reopen", "账户已开通并登录"))["next"], "send")
        self.send(trial("send"), event("send"))
        self.assertTrue(
            self.send(
                finish(
                    "send",
                    "other",
                    "send",
                    "send",
                    text="交付离线工具。取消上传。恢复上传",
                    parts=[1, 1, 2, 3],
                )
            )["complete"]
        )

    def test_one_message_can_cancel_two_items_across_a_receipt(self):
        initial = dict(
            plan(
                {"up": "发布", "mail": "通知"}, up={"output": "result"}, mail={"output": "result"}
            ),
            request="发布。通知。",
        )
        both = "两项全部取消"
        full = initial["request"] + both
        self.send(
            initial,
            trial("up"),
            event("up", "withdraw", both, part=3),
            event("up", "progress", "旧请求的准确回执", effect="done"),
        )
        self.reject(event("mail", "withdraw", full, part=2))
        v = self.send(event("mail", "withdraw", full, part=3))
        self.assertEqual(v["action"], "review")
        self.assertEqual(set(v["withdrawn"]), {"up", "mail"})
        self.assertEqual(v["bindings"], dict(up=[1, 3], mail=[2, 3]))
        self.reject(trial("mail"))
        self.assertTrue(
            self.send(
                finish(
                    "up",
                    "mail",
                    "up",
                    "mail",
                    text=full,
                    parts=[1, 2, 3, 3],
                    up=("withdraw", None),
                    mail=("withdraw", None),
                )
            )["complete"]
        )

    def test_distinct_delivery_locations_need_an_explanation_before_combining(self):
        places = []
        for name in ("east", "west"):
            path = self.root / name / "report.txt"
            path.parent.mkdir()
            path.write_bytes(b"report")
            places.append(path)
        self.send(
            plan(
                {"east": "东站报告", "west": "西站报告"},
                east={"output": "file"},
                west={"output": "file"},
            )
        )
        note = self.root / "readme.txt"
        note.write_bytes(b"notes")
        for name, path in zip(("east", "west"), places):
            self.send(trial(name))
            files = [path, note] if name == "east" else [path]
            self.send(event(name, applied="按交付目标分别确认位置"), paths=files)
        self.send(finish("east", "west"), paths=[*places, note])
        self.send(event("west", "reopen", "两个位置共用一份说明"), trial("west"))
        self.send(event("west", applied="西站原报告仍在，只补充说明"), paths=[places[1], note])
        self.assertTrue(self.send(finish("east", "west"), paths=[*places, note])["complete"])
        self.send(event("west", "reopen", "重新核查第二份"), trial("west"))
        self.send(event("west", applied="打开文件核实最新内容"), paths=places[:1])
        check = finish("east", "west")
        merged = [places[0], note]
        self.reject(check, paths=merged)
        check["audit"][1]["shared"] = "委托已调整，两站均从东站读取同一份报告"
        self.assertTrue(self.send(check, paths=merged)["complete"])

    def test_observed_file_is_not_permission_to_upload_the_same_version(self):
        path = self.root / "download.zip"
        path.write_bytes(b"package")
        self.send(
            plan({"zip": "已提供可下载文件"}, zip={"output": "file"}), trial("zip", mode="read")
        )
        self.send(event("zip", applied="在实际下载位置打开文件"), paths=[path])
        view = self.send(event("zip", "reopen", "核对交付"))
        self.assertEqual(view["observed_builds"], ["r2"])
        self.reject(trial("zip", method="上传到版本页", mode="submit"))
        self.reject(trial("zip", verify=True))
        self.send(trial("zip", method="在本地重新生成"))
        self.send(event("zip", applied="复核重新生成的本地文件"), paths=[path])
        self.assertTrue(self.send(finish("zip"), paths=[path])["complete"])

    def test_late_receipt_has_its_own_target_while_independent_work_continues(self):
        view = self.send(
            plan({"ship": "上传", "other": "整理本地文稿"}, ship={"output": "result"}),
            trial("ship", build="r1"),
            event("ship", "withdraw", "取消上传"),
        )
        self.assertEqual(view["next"], "other")
        self.assertEqual(view["pending_effects"], ["ship"])
        self.reject(event("ship", "progress", "还在核实"))
        self.reject(event("ship", "progress", effect="unknown"))
        done = event("ship", "progress", "原上传已生效", effect="done")
        self.send(event("ship", "block", resume="联网"))
        self.reject(done)
        self.send(event("ship", "reopen", "外部服务已可用"), dict(op="pause", evidence="暂缓"))
        self.reject(done)
        self.send(dict(op="resume", evidence="按原约定继续"), trial("other", mode="read"))
        before = p.ledger(self.root, "work")["attempt"]
        updated = self.send(done)
        self.assertEqual(updated["withdrawn_effects"]["ship"]["build"], "r1")
        self.assertEqual(updated["pending_effects"], [])
        self.assertEqual(p.ledger(self.root, "work")["attempt"], before)
        self.reject(done)
        self.assertEqual(self.send(event("other"))["action"], "review")

    def test_file_evidence_does_not_reclassify_a_remote_action(self):
        attached = self.root / "release.md"
        attached.write_bytes(b"release notes")
        self.send(plan({"ship": "上传并核对发布说明"}, ship={"output": "result"}), trial("ship"))
        self.send(event("ship"), paths=[attached])
        self.reject(finish("ship"))
        self.assertTrue(self.send(finish("ship"), paths=[attached])["complete"])
        view = self.send(event("ship", "reopen", "改用新版本"))
        self.assertEqual(view["output"], "result")
        self.assertTrue(view["file_required"])
        self.reject(trial("ship"))
        self.send(trial("ship", build="r3"))
        self.reject(event("ship", "stalled"))
        self.reject(trial("ship", method="另行提交", build="r3"))
        self.reject(event("ship"))
        self.send(event("ship"), paths=[attached])
        self.assertTrue(
            self.send(finish("ship", ship=("pass", "r3")), paths=[attached])["complete"]
        )

    def test_missing_condition_precedes_external_action(self):
        text = "上传报告。上传前隐藏姓名。"
        view = self.send(dict(plan({"ship": "上传报告"}, ship={"output": "result"}), request=text))
        self.assertEqual(view["unbound_parts"], [2])
        self.assertEqual(view["next_step"], dict(op="add", origin="gap", part=2))
        self.reject(trial("ship"))
        self.reject(trial("ship", mode="submit"))
        self.send(trial("ship", mode="read"), event("ship", "progress", "只读核对服务状态"))
        self.send(
            dict(
                op="add",
                id="hide",
                origin="gap",
                source="第二段",
                part=2,
                item={"accept": "确认匿名"},
            )
        )
        self.reject(trial("ship", mode="submit"))
        self.reject(trial("hide", mode="submit", build="r1", full=True))
        self.assertEqual(self.send(trial("hide"), event("hide"))["next"], "ship")
        self.send(trial("ship"), event("ship"))
        self.assertTrue(self.send(finish("ship", "hide", text=text, parts=[1, 2]))["complete"])

    def test_repository_initialization_keeps_the_unconfirmed_operation(self):
        goal = plan({"ship": "上传发布包"}, ship={"output": "result"})
        self.send(goal, trial("ship", mode="submit"))
        original = p.ledger(self.root, "work", history=True)
        linked = self.new_worktree()
        for root in (self.root, linked):
            self.assertEqual([u["job"] for u in p.ledger(root)], ["work"])
            self.assertEqual(p.ledger(root, "work")["action"], "inspect")
            self.assertEqual(p.ledger(root, "work", history=True), original)
            with self.assertRaises(p.Stop):
                p.ledger(root, "work", 0, goal)
            with self.assertRaises(p.Stop):
                p.ledger(root, "work", 2, trial("ship", mode="submit"))
        self.assertEqual(p.ledger(linked, "work", 2, event("ship"))["action"], "review")
        self.assertEqual(p.ledger(self.root, "work", history=True)[:2], original)
        self.assertEqual(p.ledger(self.root, "work")["rev"], 3)
        self.assertEqual(len(p.ledger(linked)), 1)

    def test_resolve_conflict_and_verify_observation_following_the_proposed_steps(self):
        view = self.send(
            plan(
                {"a": "规则", "b": "说明", "ship": "发布"},
                ship={"output": "result", "needs": ["a", "b"]},
            ),
            trial("a", build="r1"),
            event("a"),
            trial("b"),
            event("b"),
        )
        saved = p.ledger(self.root, "work", history=True)
        self.assertEqual(view["next_step"], {"op": "reopen", "id": "b"})
        self.reject(trial("ship", build="r1"))
        self.reject(trial("ship"))
        self.assertEqual(p.ledger(self.root, "work", history=True), saved)
        view = self.send(
            dict(view["next_step"], evidence="说明与实际版本不符"),
            trial("b", build="r1"),
            event("b"),
        )
        self.assertEqual(view["next_step"], dict(op="try", id="ship", build="r1"))
        view = self.send(
            trial("ship", build="r1", mode="read"),
            event("ship"),
            event("ship", "reopen", "再次核实"),
        )
        self.assertEqual(view["next_step"], dict(op="try", id="ship", build="r1", verify=True))
        self.assertEqual(view["observed_builds"], ["r1"])
        self.assertNotIn("applied_builds", view)
        self.reject(trial("ship", build="r1", mode="submit"))
        self.reject(trial("ship", build="r1", verify=True))
        self.send(dict(trial("ship", method="对照外部回执"), **view["next_step"]), event("ship"))
        results = {k: ("pass", "r1") for k in ("a", "b", "ship")}
        self.assertTrue(self.send(finish(*results, **results))["complete"])

    def test_reused_path_cannot_inherit_progress_from_another_project(self):
        for use_git in (False, True):
            with self.subTest(git=use_git):
                if use_git:
                    self.git("init", "-q")
                name = "repo" if use_git else "folder"
                p.ledger(self.root, name, 0, plan({"old": "旧项目"}))
                previous = self.root.parent / ("retired-" + name)
                self.assertEqual(previous.parent.resolve(), self.root.resolve().parent)
                self.root.rename(previous)
                self.root.mkdir()
                if use_git:
                    self.git("init", "-q")
                self.assertEqual(p.ledger(self.root), [])
                with self.assertRaises(p.Stop):
                    p.ledger(self.root, name)
                view = p.ledger(self.root, name, 0, plan({"new": "当前项目"}))
                self.assertEqual(view["next"], "new")

    def test_one_clause_replacement_survives_interrupt_and_independent_work(self):
        change = "把上传改成本地导出。"
        view = self.send(
            plan({"ship": "上传", "other": "独立核对"}, ship={"output": "result"}),
            trial("ship"),
            event("ship", "withdraw", change),
            trial("other", mode="read"),
            event("other"),
        )
        self.assertEqual((view["action"], view["next"]), ("inspect", "ship"))
        self.assertIn("ship", view["withdrawn"])
        self.reject(event("ship", proof="命令已返回"))
        view = self.send(
            event("ship", "progress", "已确认没有上传", effect="absent"),
            dict(
                op="add",
                id="save",
                origin="request",
                source="同一次更改",
                item={"accept": "本地导出"},
                request=change,
                part=2,
                affects=[],
                reason="独立核对不受影响",
            ),
        )
        self.assertEqual(view["request_parts"], 2)
        self.assertEqual(view["bindings"]["save"], [2])
        self.assertEqual(view["next"], "save")

    def test_explicit_read_interruption_does_not_require_submission_receipt(self):
        view = self.send(
            plan({"lookup": "查询版本"}, lookup={"output": "result"}),
            trial("lookup", mode="read"),
            event("lookup", "block", "断线", resume="恢复网络"),
            event("lookup", "reopen", "已联网"),
        )
        self.assertEqual(view["action"], "work")
        self.assertNotIn("confirm_effect", view)
        self.assertEqual(
            self.send(trial("lookup", method="读另一镜像", mode="read"), event("lookup"))["action"],
            "review",
        )

    def test_user_can_cancel_in_flight_without_reporting_success(self):
        r = self.send(
            plan({"old": "旧入口", "new": "新入口"}),
            trial("old"),
            event("old", "withdraw", "用户明确撤回当前事项"),
        )
        self.assertEqual(r["next"], "new")
        self.reject(event("old", proof="旧命令迟到"))

    def test_equal_label_different_files_and_duplicate_recheck(self):
        self.send(
            plan(
                {"qa": "候选", "ship": "公开下载"},
                qa={"output": "file"},
                ship={"needs": ["qa"], "output": "file"},
            )
        )
        self.reject({k: v for k, v in trial("qa").items() if k != "build"})
        f = self.root / "app.zip"
        f.write_bytes(b"aaa")
        self.send(trial("qa"))
        self.send(event("qa", applied="按原始要求验证候选文件"), paths=[f])
        self.send(trial("ship"))
        f.write_bytes(b"bbb")
        done = event("ship", applied="验收公开下载文件，核对说明")
        self.reject(done, paths=[f])
        f.write_bytes(b"aaa")
        self.send(done, paths=[f])
        self.assertTrue(self.send(finish("qa", "ship"), paths=[f])["complete"])

    def test_version_required_also_on_preparatory_tasks(self):
        self.send(
            plan({"edit": "续写", "zip": "压缩包"}, zip={"output": "file", "needs": ["edit"]})
        )
        self.reject({k: v for k, v in trial("edit").items() if k != "build"})

    def test_reversing_operations_can_be_a_distinct_experiment(self):
        self.send(
            plan({"save": "重开结果"}),
            trial("save", "先保存再断线"),
            event("save", "stalled", "正常保存不能区分"),
        )
        r = self.send(trial("save", "先断线再保存", change="离线操作触发本地写入路径"))
        self.assertEqual(r["action"], "inspect")

    def test_cancel_during_a_nested_repair_stops_it_without_a_fake_result(self):
        self.send(
            plan({"pdf": "整份导出", "help": "离线帮助"}),
            addition("last", "bug", parent="pdf"),
            addition("font", "bug", parent="last"),
            trial("font"),
        )
        r = self.send(event("pdf", "withdraw", "用户取消 PDF"))
        self.assertEqual((r["action"], r["next"]), ("work", "help"))
        self.reject(event("font", proof="迟到的报告"))
        self.assertEqual(
            self.send(event("pdf", "reopen", "用户恢复 PDF", request="恢复 PDF 功能"))["next"],
            "font",
        )

    def test_adopting_a_late_gap_rechecks_affected_legacy_output(self):
        self.seed_legacy([self.root])
        e = dict(op="adopt", brief={"run": "启动", "draft": "启动时恢复旧草稿"})
        self.reject(e)
        self.send(dict(e, affects=["run"], reason="启动时需要读回草稿"))
        self.send(trial("draft", build="r3"), event("draft"))
        self.assertEqual(p.ledger(self.root, "work")["next"], "run")
        self.reject(finish("run", "draft"))
        self.reject(trial("run", build="r2"))
        self.send(trial("run", build="r3"), event("run", proof="r3 启动时读回草稿"))
        self.assertTrue(
            self.send(finish("run", "draft", run=("pass", "r3"), draft=("pass", "r3")))["complete"]
        )

    def test_cosmetic_changes_do_not_count_as_new_progress(self):
        self.send(
            plan({"load": "打开文档"}),
            trial("load", "打开旧文档"),
            event("load", "progress", "仍在等待结果"),
            trial("load", "读取转换记录"),
        )
        self.reject(event("load", "progress", "仍在等待，结果。"))
        self.assertEqual(self.send(event("load", "stalled", "仍在等待结果"))["action"], "change")

    def test_legacy_release_must_match_the_tested_build_after_adoption(self):
        self.seed_legacy(
            [self.root],
            [
                dict(
                    goal="补发",
                    source="旧要求",
                    items={
                        "run": dict(kind="core", accept="启动"),
                        "get": dict(kind="must", accept="能下载", needs=["run"]),
                    },
                ),
                trial("run", build="r2"),
                event("run"),
                trial("get", build="r1"),
                event("get"),
                old_finish("run", "get"),
            ],
        )
        self.send(dict(op="adopt", brief={"run": "启动", "get": "能下载"}))
        self.reject(finish("run", "get"))
        self.assertEqual(p.ledger(self.root, "work")["next"], "get")
        self.send(trial("get", build="r2"), event("get", proof="重新下载 r2 并打开"))
        self.assertTrue(self.send(finish("run", "get"))["complete"])
