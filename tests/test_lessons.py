"""A suggestion must change the evidence or be explicitly set aside."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import lessons
from scripts import progress as p
from scripts import sync_lessons as sync


class LessonTest(unittest.TestCase):
    def test_all_current_triggers_and_new_rows_are_discoverable(self):
        raw = lessons.TABLE.read_text(encoding="utf8")
        triggers = [s.split(" | ")[0][2:] for s in raw.split(lessons.HEADER)[1].splitlines()]
        for trigger in triggers:
            with self.subTest(trigger=trigger):
                self.assertEqual(lessons.matches(trigger)[0]["when"], trigger)
        extra = raw + "| 扫描仪卡纸后 | 对照两面原页 | 不缺页不重排 |\n"
        self.assertEqual(lessons.matches("扫描仪卡纸后", text=extra)[0]["check"], "对照两面原页")

    def test_task_phrases_and_unrelated_work(self):
        for query, expected in [
            ("之前的设置突然不起作用", "失效"),
            ("手机和电脑同步草稿，断网后重开", "多台设备"),
            ("连续点击登录按钮后没有反应", "连续操作"),
            ("替换现有流程的实现，检查升级后是否需要人工配置", "替换已有流程"),
            ("同一个任务开了好多入口时", "多种完成方式"),
            ("稳定版和预览版下载入口", "预览版"),
        ]:
            with self.subTest(query=query):
                self.assertIn(expected, lessons.matches(query)[0]["when"])
        for query in ["修改帮助文案", "按钮圆角", "只改拼写", "城市内骑自行车"]:
            self.assertEqual(lessons.matches(query), [])

    def test_cross_session_evidence_and_no_retroactive_checks(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, CODEX_HOME=home):
            root = Path(home) / "app"
            root.mkdir()

            def record(job, rev, event):
                return p.ledger(root, job, rev, event)

            brief = dict(goal="检查导出", source="业务约定", request="检查导出", brief={"verify": "连续点击按钮后没有反应"})
            begin = dict(
                op="try", id="verify", method="连续点击", why="确认实际结果", yes="接受", no="改进"
            )
            done = dict(op="pass", id="verify", evidence="入口可用")
            for job, field, result in [
                ("a", "applied", "延迟首次回调再连按两次，列表只更新一次"),
                ("b", "skip", "设备键设有物理联锁，不能连按"),
            ]:
                record(job, 0, brief)
                s = record(job, 1, begin)
                self.assertIn("连续操作", s["lesson"]["when"])
                with patch.object(lessons, "matches", return_value=[]):
                    self.assertEqual(p.ledger(root, job)["lesson"], s["lesson"])
                    for ev in [
                        done,
                        dict(done, applied="已检查"),
                        dict(done, applied=s["lesson"]["check"]),
                        dict(done, applied=result, skip=result),
                    ]:
                        with self.assertRaises(p.Stop):
                            record(job, 2, ev)
                    self.assertEqual(record(job, 2, dict(done, **{field: result}))["action"], "review")
                self.assertEqual(p.ledger(root, job)["items"]["verify"][field], result)
            record("short", 0, dict(brief, brief={"verify": "修正图例"}))
            r = record("short", 1, dict(begin, method="直接重开"))
            self.assertNotIn("lesson", r)
            self.assertEqual(record("short", 2, done)["action"], "review")

    def test_similar_public_check_prompts_review_before_remote_write(self):
        proposal = dict(
            when="给现有工作流程更换入口时",
            check="比较更新前后需要的人工操作",
            verify="换到全新环境，确认第一步能直接操作",
        )
        data = lessons.TABLE.read_text(encoding="utf8").encode("utf8")
        with (
            patch.object(sync, "authorize", return_value=("owner/product-doctor", "a" * 40)),
            patch.object(sync, "run", return_value=data),
            patch.object(sync, "submit") as submit,
        ):
            preview = sync.sync(proposal)
            self.assertIn("替换已有流程", preview)
            with self.assertRaisesRegex(sync.Stop, "相近经验"):
                sync.sync(proposal, preview.splitlines()[-1])
            submit.assert_not_called()

    def test_file_delivery_is_found_from_the_action_even_for_a_bare_filename(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, CODEX_HOME=home):
            root = Path(home) / "app"
            root.mkdir()
            start = dict(
                goal="离线交接",
                source="用户交付要求", request="用户交付要求",
                brief={"pack": "out/shift.zip"},
                items={"pack": {"output": "file"}},
            )
            hint = p.ledger(root, "files", 0, start)["lesson"]
            self.assertIn("交付", hint["when"])
            trial = dict(
                op="try", id="pack", build="r1", why="核对成品", method="解压", yes="交付", no="修复"
            )
            reply = p.ledger(root, "files", 1, trial)
            self.assertEqual(reply["lesson"], hint)
            sample = root / "file"
            sample.write_bytes(b"qa")
            with self.assertRaisesRegex(p.Stop, "applied"):
                p.ledger(
                    root, "files", 2, dict(op="pass", id="pack", evidence="文件已生成"), paths=[sample]
                )
