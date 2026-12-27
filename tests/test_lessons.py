"""The reader chooses a check. The ledger retains the actual check and evidence."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import lessons
from scripts import progress as p
from scripts import sync_lessons as sync


class LessonTest(unittest.TestCase):
    def test_catalog_covers_the_whole_table_and_new_rows(self):
        raw = lessons.TABLE.read_text(encoding="utf8")
        triggers = [s.split(" | ")[0][2:] for s in raw.split(lessons.HEADER)[1].splitlines()]
        rows = lessons.catalog(raw)
        self.assertEqual(list(lessons.index(rows).values()), triggers)
        for key, trigger in lessons.index(rows).items():
            self.assertEqual(lessons.selected(rows, key)["when"], trigger)
        extra = raw + "| 扫描仪卡纸后 | 对照两面原页 | 不缺页不重排 |\n"
        added = lessons.catalog(extra)
        [key] = set(added) - set(rows)
        self.assertEqual(added[key]["check"], "对照两面原页")
        with self.assertRaises(ValueError):
            lessons.catalog(extra + extra.splitlines()[-1] + "\n")

    def test_a_task_name_or_a_forged_check_cannot_select_a_lesson(self):
        rows = lessons.catalog()
        for key in ("之前的设置突然不起作用", "连续点击登录按钮", None, dict(when="made up")):
            with self.assertRaises(ValueError):
                lessons.selected(rows, key)

    def test_cross_session_evidence_and_no_retroactive_checks(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, CODEX_HOME=home):
            root = Path(home) / "app"
            root.mkdir()

            def record(job, rev, event):
                return p.ledger(root, job, rev, event)

            brief = dict(
                goal="检查导出",
                source="业务约定",
                request="检查导出",
                brief={"verify": "连续点击按钮后没有反应"},
            )
            begin = dict(
                op="try", id="verify", method="连续点击", why="确认实际结果", yes="接受", no="改进"
            )
            done = dict(op="pass", id="verify", evidence="入口可用")
            for job, field, result in [
                ("a", "applied", "2次1单"),
                ("b", "skip", "设备键设有物理联锁，不能连按"),
            ]:
                record(job, 0, brief)
                key = next(
                    k
                    for k, title in lessons.index(lessons.catalog()).items()
                    if "连续操作" in title
                )
                for extra in (
                    dict(lesson_id="invalid"),
                    dict(lesson_id=123),
                    dict(lesson=lessons.catalog()[key]),
                ):
                    with self.assertRaises(p.Stop):
                        record(job, 1, dict(begin, **extra))
                s = record(job, 1, dict(begin, lesson_id=key))
                self.assertIn("连续操作", s["lesson"]["when"])
                with patch.object(
                    lessons, "catalog", side_effect=AssertionError("must replay saved evidence")
                ):
                    self.assertEqual(p.ledger(root, job)["lesson"], s["lesson"])
                    for ev in [
                        done,
                        dict(done, applied=" "),
                        dict(done, applied=s["lesson"]["check"]),
                        dict(done, applied=result, skip=result),
                    ]:
                        with self.assertRaises(p.Stop):
                            record(job, 2, ev)
                    self.assertEqual(
                        record(job, 2, dict(done, **{field: result}))["action"], "review"
                    )
                self.assertEqual(p.ledger(root, job)["items"]["verify"][field], result)
            record("short", 0, dict(brief, brief={"verify": "修正图例"}))
            r = record("short", 1, begin)
            self.assertNotIn("lesson", r)
            self.assertEqual(record("short", 2, done)["action"], "review")

    def test_new_public_check_needs_review_of_the_entire_catalog_before_remote_write(self):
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
            for trigger in lessons.index(lessons.catalog()).values():
                self.assertIn(trigger, preview)
            with self.assertRaisesRegex(sync.Stop, "经验目录"):
                sync.sync(proposal, preview.splitlines()[-1])
            submit.assert_not_called()

    def test_explicit_check_is_preserved_for_a_bare_filename(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, CODEX_HOME=home):
            root = Path(home) / "app"
            root.mkdir()
            start = dict(
                goal="离线交接",
                source="用户交付要求",
                request="用户交付要求",
                brief={"pack": "out/shift.zip"},
                items={"pack": {"output": "file"}},
            )
            initial = p.ledger(root, "files", 0, start)
            self.assertNotIn("lesson", initial)
            self.assertIn("lessons.py", initial["lesson_index"])
            hint = next(row for row in lessons.catalog().values() if "交付" in row["when"])
            trial = dict(
                op="try",
                id="pack",
                lesson_id=hint["id"],
                build="r1",
                why="核对成品",
                method="解压",
                yes="交付",
                no="修复",
            )
            reply = p.ledger(root, "files", 1, trial)
            self.assertEqual(reply["lesson"], hint)
            sample = root / "file"
            sample.write_bytes(b"qa")
            with self.assertRaisesRegex(p.Stop, "applied"):
                p.ledger(
                    root,
                    "files",
                    2,
                    dict(op="pass", id="pack", evidence="文件已生成"),
                    paths=[sample],
                )
