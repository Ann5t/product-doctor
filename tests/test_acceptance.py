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
        request = "发布更新并启用本机版本"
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
        self.send(
            plan({"old": "旧入口"}),
            dict(op="withdraw", id="old", evidence="用户撤销", request=change),
        )
        view = self.send(
            dict(
                op="add",
                id="new",
                origin="request",
                source="新要求",
                item={"accept": "导出"},
                request=change,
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

    def test_urgent_prerequisite_stays_ahead_but_a_block_leaves_room_for_work(self):
        s = plan(
            {"badge": "显示标签", "read": "分析损坏页", "restore": "找回丢失内容"},
            restore={"kind": "risk", "needs": ["read"]},
        )
        self.assertEqual(self.send(s)["next"], "read")
        r = self.send(trial("read", "直接重启"), event("read", "stalled", "没读到损坏页"))
        self.assertEqual((r["action"], r["next"]), ("change", "read"))
        self.reject(trial("badge"))
        self.reject(trial("badge", instead="更快"))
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

    def test_punctuation_and_no_change_are_not_a_new_method(self):
        self.send(
            plan({"save": "草稿恢复"}),
            trial("save", "重启应用检查草稿"),
            event("save", "stalled", "没有新线索"),
        )
        for method in ("重启应用，检查草稿", " 重启应用 检查草稿。", "检查草稿（重启应用）"):
            self.reject(trial("save", method))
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
        self.reject(trial("save", "先保存，再断线", change="只改变标点毫无意义"))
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
