"""Exercise the actual ledger and CLI on disposable, invented histories only."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from scripts import migration as m
from scripts import progress as p


def old_start(key="send", **fields):
    return dict(
        goal="按原约定交付",
        source="原始清单",
        request="发布",
        brief={key: "发布"},
        items={key: fields},
    )


def trial(key="send", method="提交发布", **fields):
    return dict(
        op="try", id=key, build="r1", method=method, why="检查发布", yes="交付", no="修正", **fields
    )


def result(op="pass", **fields):
    return dict(op=op, id="send", evidence="核对版本", **fields)


def old_events(*events, schema=16):
    stamped = []
    for i, event in enumerate(events):
        row = p.requirements.capture(event, i == 0, old=True)
        row.pop("literal", None)
        stamped.append(dict(row, schema=schema))
    return stamped


class MigrationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "项目甲"
        self.root.mkdir()
        self.home = self.base / "用户 #1"
        self.path = self.home / "product-doctor-state" / "progress.sqlite3"
        env = patch.dict(os.environ, CODEX_HOME=str(self.home), PYTHONUTF8="1")
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, *args, tool=m, code=0):
        result = subprocess.run(
            [sys.executable, "-B", tool.__file__, *map(str, args)],
            cwd=self.root,
            encoding="utf-8",
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stderr if code else json.loads(result.stdout)

    def seed(self, events=None, *, root=None, job="work"):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        rows = events or old_events(old_start(output="result"), trial())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS steps (
                project TEXT, job TEXT, rev INTEGER, event TEXT NOT NULL,
                PRIMARY KEY(project,job,rev)) WITHOUT ROWID""")
            db.executemany(
                "INSERT INTO steps VALUES (?,?,?,?)",
                [
                    (p.normalized(root or self.root), job, i, json.dumps(e))
                    for i, e in enumerate(rows, 1)
                ],
            )

    def test_empty_new_and_relative_homes(self):
        for mode in ("--check", "--apply"):
            self.assertEqual(self.run_cli(mode)["status"], "empty")
        self.assertFalse(self.home.exists())
        with patch.dict(os.environ, CODEX_HOME="private"):
            self.run_cli("--apply", code=2)
        self.assertFalse((self.root / "private").exists())
        p.ledger(self.root, "native", 0, old_start())
        before = self.path.read_bytes()
        self.assertEqual(self.run_cli("--apply")["status"], "current")
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(p.ledger(self.root, "native", history=True)[0]["event"]["schema"], 17)

    def test_refuse_link_to_another_database(self):
        self.seed()
        link = self.base / "独立记录"
        os.link(self.path, link)
        before = link.read_bytes()
        self.run_cli("--apply", code=2)
        self.assertEqual(link.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_all_projects_history_backup_and_restart(self):
        self.seed()
        other = self.base / "项目乙"
        other.mkdir()
        self.seed(
            [
                dict(
                    goal="旧委托", source="验收单", items={"run": dict(kind="core", accept="启动")}
                ),
                trial("run", "安装后启动"),
                dict(op="pass", id="run", evidence="重开可用"),
                dict(op="finish", checked=["run"], evidence="满足原约定"),
            ],
            root=other,
        )
        self.seed(
            old_events(old_start(), result("block", resume="设备接入"), schema=14), job="held"
        )
        p.ledger(self.root, "new", 0, old_start())
        previous = {
            (root, job): (p.ledger(root, job), p.ledger(root, job, history=True))
            for root, job in (
                (self.root, "work"),
                (self.root, "held"),
                (self.root, "new"),
                (other, "work"),
            )
        }
        contents = self.path.read_bytes()
        plan = self.run_cli("--check")
        self.assertEqual((plan["pending"], len(plan["tasks"])), (3, 4))
        self.assertEqual(contents, self.path.read_bytes())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(plan, m.migrate())
        conversion = self.run_cli("--apply", "--expect", plan["digest"])
        self.assertEqual(conversion["status"], "migrated")
        self.assertEqual(conversion["tasks"], plan["tasks"])
        copy = Path(conversion["backup"])
        self.assertEqual(copy.parent.parent, self.path.parent)
        with closing(sqlite3.connect(copy)) as db:
            self.assertEqual(m.inventory(db)[1], plan["digest"])
            self.assertNotIn("snapshots", m.tables(db))
        with patch.object(m.history, "replay", side_effect=AssertionError("old replay")):
            for (root, job), (detail, events) in previous.items():
                self.assertEqual(p.ledger(root, job), detail)
                self.assertEqual(p.ledger(root, job, history=True), events)
            self.assertEqual(p.ledger(self.root, "held")["blocked"], ["send"])
            self.assertTrue(p.ledger(other, "work")["historical_complete"])
            self.assertFalse(p.ledger(other, "work")["complete"])
            before = self.path.read_bytes()
            repeat = m.migrate(apply=True, expect=plan["digest"])
            self.assertEqual(
                (repeat["status"], repeat["backup"], repeat["pending"]), ("current", None, 0)
            )
            self.assertEqual(before, self.path.read_bytes())
            self.assertEqual(self.run_cli("--check"), repeat)
            self.assertEqual(self.run_cli(other, "work", tool=p)["action"], "review")
            p.ledger(other, "work", 4, dict(op="adopt", brief={"run": "启动"}))
            self.assertEqual(p.ledger(other, "work")["rev"], 5)
            self.assertEqual(p.ledger(self.root, "work")["rev"], 2)
            p.ledger(other, "another", 0, old_start())
            self.assertEqual(m.migrate()["pending"], 0)

    def test_unknown_request_and_withdrawal_survive_switch(self):
        events = old_events(
            old_start(output="result"),
            trial(),
            dict(op="withdraw", id="send", evidence="明确撤回", request="取消发布"),
        )
        self.seed(events)
        plan = m.migrate(apply=True)
        self.assertEqual(plan["tasks"][0]["outstanding"], ["send"])
        pending = self.run_cli(self.root, "work", tool=p)
        self.assertEqual((pending["action"], pending["pending_effects"]), ("inspect", ["send"]))
        with self.assertRaises(p.Stop):
            p.ledger(self.root, "work", 3, trial(method="再次提交"))
        receipt = p.ledger(self.root, "work", 3, result("progress", effect="done"))
        self.assertEqual(receipt["withdrawn_applied"], {"send": ["r1"]})
        self.assertEqual(receipt["withdrawn"], ["send"])
        with patch.object(m.history, "replay", side_effect=AssertionError("old replay")):
            self.assertEqual(p.ledger(self.root, "work")["withdrawn_applied"], {"send": ["r1"]})
            history = p.ledger(self.root, "work", history=True)
            self.assertEqual([e["event"] for e in history[:-1]], events)
            self.assertEqual(history[-1]["event"]["schema"], 17)
            self.assertEqual(m.migrate()["tasks"][0]["outstanding"], [])

    def test_complete_audit_has_provenance_until_replaced(self):
        audit = dict(
            op="finish",
            request="发布",
            audit=[dict(part=1, id="send", status="pass", build="r1", seen="打开正式版本")],
        )
        self.seed(old_events(old_start(), trial(), result(), audit))
        m.migrate(apply=True)
        before = p.ledger(self.root, "work")
        self.assertTrue(before["complete"])
        self.assertIn("historical_review", before)
        self.assertIn("source_note", before)
        for n, op in enumerate(["pause", "resume"], 4):
            p.ledger(self.root, "work", n, dict(op=op, evidence="用户要求"))
        self.assertIn("historical_review", p.ledger(self.root, "work"))
        p.ledger(self.root, "work", 6, result("reopen"))
        p.ledger(self.root, "work", 7, trial(method="重新实测"))
        p.ledger(self.root, "work", 8, result())
        p.ledger(self.root, "work", 9, audit)
        view = p.ledger(self.root, "work")
        self.assertTrue(view["complete"])
        self.assertNotIn("historical_review", view)
        self.assertNotIn("source_note", view)

    def test_cross_version_amendment_and_file_evidence(self):
        self.seed(old_events(old_start(output="file"), trial(), schema=15))
        path = self.root / "交付.txt"
        path.write_text("已核验", encoding="utf-8")
        p.ledger(self.root, "work", 2, result(), paths=[path])
        p.ledger(
            self.root,
            "work",
            3,
            dict(
                op="add",
                id="second",
                origin="request",
                item=dict(accept="交说明"),
                source="补充约定",
                request="交说明。",
                affects=[],
                reason="增补独立成果",
            ),
        )
        view = p.ledger(self.root, "work")
        original = p.ledger(self.root, "work", history=True)
        path.unlink()
        converted = self.run_cli("--apply")
        self.assertEqual(converted["status"], "migrated")
        resumed = self.run_cli(self.root, "work", tool=p)
        self.assertEqual(resumed, view)
        self.assertEqual(p.ledger(self.root, "work", history=True), original)
        self.assertEqual(self.run_cli("--check")["digest"], converted["digest"])
        self.assertEqual(resumed["bindings"], {"send": [1], "second": [2]})
        self.assertEqual(resumed["items"]["send"]["files"], original[2]["event"]["files"])
        self.assertFalse(path.exists())

    def test_independent_file_order_keeps_its_destination_on_upgrade(self):
        original = self.root / "backup.dat"
        original.write_bytes(b"copy")
        self.seed(old_events(
            old_start(output="file"),
            trial(),
            p.receipts(result(), [original]),
            dict(op="add", id="second", origin="request", request="另交副本。",
                 item=dict(accept="总部独立备份", output="file"), source="追加",
                 affects=[], reason="单独保留"),
        ))
        self.run_cli("--apply")
        p.ledger(self.root, "work", 4, trial("second"))
        evidence = dict(result(), id="second")
        with self.assertRaises(p.Stop):
            p.ledger(self.root, "work", 5, evidence, paths=[original])
        other = self.root / "总部" / original.name
        other.parent.mkdir()
        shutil.copyfile(original, other)
        view = p.ledger(self.root, "work", 5, evidence, paths=[other])
        self.assertEqual(view["action"], "review")

    def test_change_between_check_and_apply_requires_fresh_inventory(self):
        self.seed()
        check = m.migrate()
        p.ledger(self.root, "work", 2, dict(op="pause", evidence="保持停点"))
        self.run_cli("--apply", "--expect", check["digest"], code=2)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(m.migrate(apply=True)["status"], "migrated")
        self.assertEqual(p.ledger(self.root, "work")["action"], "pause")

    def test_hard_stop_before_commit_and_resume(self):
        self.seed()
        expected = m.migrate()
        crash = """
import os
from scripts import migration as m
install = m.install
def stop(db, pending):
    install(db, pending)
    os._exit(73)
m.install = stop
m.migrate(apply=True)
"""
        child = subprocess.run(
            [sys.executable, "-B", "-c", crash],
            cwd=Path(m.__file__).resolve().parents[1],
            timeout=20,
        )
        self.assertEqual(child.returncode, 73)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertNotIn("snapshots", m.tables(db))
        self.assertEqual(m.migrate(), expected)
        result = m.migrate(apply=True, expect=expected["digest"])
        self.assertEqual(result["tasks"], expected["tasks"])
        self.assertEqual(m.migrate()["status"], "current")
        self.assertEqual(len(list(self.path.parent.glob("backup-*/progress.sqlite3"))), 2)

    def test_simultaneous_migrations_and_recovery_in_a_clean_home(self):
        self.seed()
        prior = m.migrate()
        clients = [
            subprocess.Popen(
                [sys.executable, "-B", m.__file__, "--apply", "--expect", prior["digest"]],
                cwd=self.root,
                encoding="utf-8",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            for _ in range(2)
        ]
        reports = []
        for client in clients:
            stdout, stderr = client.communicate(timeout=20)
            self.assertEqual(client.returncode, 0, stderr)
            reports.append(json.loads(stdout))
        self.assertEqual(sorted(x["status"] for x in reports), ["current", "migrated"])
        copies = list(self.path.parent.glob("backup-*/progress.sqlite3"))
        self.assertEqual(len(copies), 1)
        original = p.ledger(self.root, "work")
        p.ledger(self.root, "work", 2, result())
        recovery = self.base / "恢复"
        destination = recovery / "product-doctor-state"
        destination.mkdir(parents=True)
        shutil.copyfile(copies[0], destination / self.path.name)
        with patch.dict(os.environ, CODEX_HOME=str(recovery)):
            self.assertEqual(self.run_cli("--check"), prior)
            self.assertEqual(self.run_cli(self.root, "work", tool=p), original)
        self.assertEqual(p.ledger(self.root, "work")["rev"], 3)

    def test_excludes_late_writers_and_handles_wal(self):
        self.seed()
        original = m.backup
        with closing(sqlite3.connect(self.path, timeout=0)) as old:
            old.execute("PRAGMA journal_mode=WAL")
            old.execute("UPDATE steps SET event=event || ' '")
            old.commit()

            def competing_write(path, db):
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    old.execute("BEGIN IMMEDIATE")
                return original(path, db)

            with patch.object(m, "backup", competing_write):
                converted = m.migrate(apply=True)
            with self.assertRaisesRegex(sqlite3.OperationalError, "product_doctor_schema"):
                old.execute("INSERT INTO steps VALUES ('p','x',1,'{}')")
            old.rollback()
            copy_path = Path(converted["backup"])
            self.assertEqual(list(copy_path.parent.iterdir()), [copy_path])
            with closing(sqlite3.connect(converted["backup"])) as copy:
                self.assertEqual(m.inventory(copy)[1], converted["digest"])
            self.assertEqual(p.ledger(self.root, "work", 2, result())["rev"], 3)

    def test_missing_or_damaged_snapshot_and_changed_history(self):
        self.seed()
        m.migrate(apply=True)
        for sql in (
            "DROP TABLE snapshots",
            "DROP TRIGGER current_writer",
            "UPDATE snapshots SET state='{}'",
            "UPDATE snapshots SET rev=9",
            "DELETE FROM snapshots",
            "UPDATE steps SET event=event || ' '",
            "DELETE FROM steps WHERE rev=2",
        ):
            with self.subTest(sql=sql), closing(sqlite3.connect(self.path)) as db:
                db.execute("BEGIN")
                db.execute(sql)
                with self.assertRaises(p.Stop):
                    m.inventory(db)
                db.rollback()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE snapshots SET state='{}'")
        self.run_cli(self.root, "work", tool=p, code=2)
        self.assertEqual(len(self.run_cli(self.root, "work", "--history", tool=p)), 2)
        self.run_cli("--apply", code=2)

    def test_unsupported_rows_and_types_abort_whole_switch(self):
        self.seed()
        self.seed([dict(old_start(), schema=999)], job="future")
        before = self.path.read_bytes()
        self.run_cli("--apply", code=2)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        with self.assertRaises(p.Stop):
            m.pack(object())
        for value in (["unknown", []], ["Facts", {}], ["list", {}], 1.2):
            with self.assertRaises(p.Stop):
                m.unpack(value)

    def test_backup_or_validation_failure_does_not_switch(self):
        self.seed()
        before = m.migrate()
        with patch.object(m, "backup", side_effect=OSError("out of space")):
            with self.assertRaises(OSError):
                m.migrate(apply=True)
        save = m.install

        def damage(db, pending):
            save(db, pending)
            db.execute("UPDATE snapshots SET seal='bad'")

        with patch.object(m, "install", damage):
            with self.assertRaises(p.Stop):
                m.migrate(apply=True)
        self.assertEqual(m.migrate(), before)
        self.assertEqual(m.migrate(apply=True)["tasks"], before["tasks"])
