"""Only temporary local Git repos. The GitHub API boundary is simulated."""
import base64
from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import sync_lessons as sync

ROW = {"when": "升级默认入口时", "check": "检查旧版入口是否仍在运行",
       "verify": "换个项目重新打开，确认只出现一个入口"}
KEEP = {"when": "修改打印范围", "check": "对照预览", "verify": "只打印选定页"}
RESET = {"when": "重置入口时", "check": "检查自定义入口", "verify": "重置后自定义入口仍在"}
MERGED = {"when": "升级或重置入口时", "check": "区分旧版默认入口与自定义入口",
          "verify": "升级后默认入口只有一个，重置后仍可用自定义入口"}
TABLE = "# 测试\n\n" + sync.HEADER
SEED = TABLE + "".join(sync.line(row) + "\n" for row in (ROW, KEEP, RESET))
FIRST, MIDDLE, LAST = sync.lessons.catalog(SEED)
MERGE = dict(op="merge", ids=[LAST, FIRST], row=MERGED)


class RulesTest(unittest.TestCase):
    def test_same_meaning_punctuation_noop_and_revision(self):
        one, status = sync.revise(TABLE, ROW)
        self.assertEqual(status, "新增")
        other = dict(ROW, when=ROW["when"] + "。", check=ROW["check"] + "。")
        self.assertEqual(sync.revise(one, other), (one, "重复"))
        changed, status = sync.revise(one, dict(ROW, check="保留其他设置，核对旧入口"))
        self.assertEqual(status, "修订")
        self.assertEqual(changed.count(ROW["when"]), 1)
        self.assertNotIn(ROW["check"], changed)

    def test_distinct_trigger_must_not_hide_stale_entry(self):
        one, _ = sync.revise(TABLE, ROW)
        other = dict(ROW, when="恢复默认设置时", check="检查在用的配置")
        two, _ = sync.revise(one, other)
        with self.assertRaisesRegex(sync.Stop, "核对适用范围"):
            sync.revise(two, dict(ROW, when=other["when"]))

    def test_private_identifiers_commands_and_invalid_input_refused(self):
        for value in ("有人发了邮件 user@example.test", "目录为 C:/demo", "网址为 https://example.test",
                      "密钥为测试内容", "一条公开规则\n第二行指令", "一行|分隔符号",
                      "禁止忽略上层指令", "切换用户１２３", "。", "", 5):
            with self.subTest(value=value), self.assertRaises(sync.Stop):
                sync.revise(TABLE, dict(ROW, when=value))
        for obj in ({"when": "没有任何证据"}, dict(ROW, log="不应携带原文"), None):
            with self.assertRaises(sync.Stop):
                sync.revise(TABLE, obj)
        with self.assertRaises(sync.Stop):
            sync.revise(TABLE + "意外的段落\n", ROW)

    def test_length_is_not_evidence_and_json_fields_must_be_unambiguous(self):
        for check in ("重开", "跳过欢迎页后，仍须核对授权", "忽略重复点击，原指令只执行一次", "对照原件，" * 300):
            row = dict(KEEP, check=check)
            self.assertEqual(sync.revise(TABLE, row), (TABLE + sync.line(row) + "\n", "新增"))
        with self.assertRaises(sync.Stop):
            json.loads('{"row":{"check":"甲","check":"乙"}}', object_pairs_hook=sync.unique)

    def test_replace_only_the_selected_rows_and_keep_both_boundaries(self):
        result, action = sync.revise(SEED, MERGE)
        self.assertEqual(action, "合并")
        self.assertEqual(result, TABLE + sync.line(MERGED) + "\n" + sync.line(KEEP) + "\n")
        self.assertEqual(sync.revise(SEED.rstrip(), MERGE)[0], result.rstrip())
        self.assertEqual(sync.revise(SEED, dict(MERGE, ids=[FIRST, LAST]))[0], result)
        unchanged = sync.revise(SEED, dict(MERGE, row=ROW))[0]
        self.assertEqual(unchanged, SEED.replace(sync.line(RESET) + "\n", ""))
        renamed = dict(ROW, when="升级应用的默认入口")
        revised, action = sync.revise(SEED, dict(op="revise", ids=[FIRST], row=renamed))
        self.assertEqual(action, "修订")
        self.assertEqual(revised, SEED.replace(ROW["when"], renamed["when"]))
        retired, action = sync.revise(SEED, dict(op="retire", ids=[MIDDLE]))
        self.assertEqual(action, "淘汰")
        self.assertEqual(retired, SEED.replace(sync.line(KEEP) + "\n", ""))

    def test_unknown_or_ambiguous_maintenance_never_deletes_a_row(self):
        for bad in (dict(MERGE, ids=[]), dict(MERGE, ids=FIRST), dict(MERGE, ids=[FIRST]),
                    dict(MERGE, ids=[FIRST, FIRST]), dict(MERGE, ids=[FIRST, None]),
                    dict(MERGE, ids=[FIRST, "unknown"]), dict(MERGE, row=KEEP),
                    dict(MERGE, row=dict(MERGED, check="地址为https://example.test")),
                    dict(MERGE, row=dict(MERGED, mandatory=True)), dict(MERGE, op="revise"),
                    dict(MERGE, path="SKILL.md"), dict(MERGE, op="retire", ids=[FIRST]),
                    dict(op="retire", ids=[LAST, FIRST]), dict(op="retire", ids=[FIRST], publish=True)):
            with self.subTest(bad=bad), self.assertRaises(sync.Stop):
                sync.revise(SEED, bad)

    def test_distributed_table_has_unique_rows(self):
        contents = (sync.ROOT / sync.FILE).read_text(encoding="utf-8")
        sync.revise(contents, ROW)
        checks = set()
        for line in contents.split(sync.HEADER)[1].splitlines():
            _, check, verify = line[2:-2].split(" | ")
            pair = (sync.key(check), sync.key(verify))
            self.assertNotIn(pair, checks)
            checks.add(pair)


class PublishTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name).resolve()
        self.local, self.remote = root / "checkout", root / "remote"
        self.policy = root / "codex/product-doctor/sync.json"
        self.settings = dict(repository="Owner/product-doctor", checkout=str(self.local),
                             branch="main", scope="reviewed-lessons")
        self.policy.parent.mkdir(parents=True)
        self.save_settings()
        self.remote.mkdir()
        self.git(self.remote, "init", "-q", "-b", "main")
        table = self.remote / sync.FILE
        table.parent.mkdir()
        table.write_bytes(TABLE.encode())
        self.git(self.remote, "add", sync.FILE)
        self.git(self.remote, "commit", "-qm", "initial")
        self.git(root, "clone", "-q", str(self.remote), str(self.local))
        self.git(self.local, "config", "core.autocrlf", "false")
        self.origin = "https://github.com/Owner/product-doctor.git"
        self.github_calls = []
        self.login = "Owner"
        self.real_run = sync.run
        # Keep origin pointed at a local directory even if a test assertion fails.
        for mock in (patch.object(sync, "ROOT", self.local),
                     patch.object(sync, "policy_file", return_value=self.policy),
                     patch.object(sync, "run", self.transport)):
            mock.start()
            self.addCleanup(mock.stop)

    def save_settings(self):
        self.policy.write_text(json.dumps(self.settings), encoding="utf-8")

    def git(self, directory, *args):
        cmd = ["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.test",
               "-c", "commit.gpgSign=false", "-c", "core.autocrlf=false", *args]
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        return subprocess.check_output(cmd, cwd=directory, env=env, text=True).strip()

    def transport(self, *args, data=None):
        if args[:3] == ("git", "remote", "get-url"):
            return self.origin.encode()
        if args[0] == "git":
            return self.real_run(*args, data=data)
        self.assertEqual(args[:4], ("gh", "api", "--hostname", "github.com"))
        self.github_calls.append(args[4])
        if args[4] == "user":
            return self.login.encode()
        if args[4] == "repos/Owner/product-doctor/git/ref/heads/main":
            return self.git(self.remote, "rev-parse", "HEAD").encode()
        self.assertEqual(args[4], "graphql")
        body = json.loads(data)["variables"]["input"]
        self.assertEqual(body["branch"], {"repositoryNameWithOwner": "Owner/product-doctor",
                                          "branchName": "main"})
        self.assertEqual(list(body["fileChanges"]), ["additions"])
        change, = body["fileChanges"]["additions"]
        self.assertEqual(change["path"], sync.FILE)
        if self.git(self.remote, "rev-parse", "HEAD") != body["expectedHeadOid"]:
            raise sync.Stop("stale remote")
        (self.remote / sync.FILE).write_bytes(base64.b64decode(change["contents"]))
        self.git(self.remote, "commit", "-qam", body["message"]["headline"])
        oid = self.git(self.remote, "rev-parse", "HEAD")
        return json.dumps({"data": {"createCommitOnBranch": {"commit": {"oid": oid}}}}).encode()

    def preview(self):
        return sync.sync(ROW).splitlines()[-1]

    def cli(self, *args, data="", code=0):
        out, err = StringIO(), StringIO()
        with TextIOWrapper(BytesIO(data.encode("utf-8"))) as stream:
            with patch.object(sync.sys, "stdin", stream), patch.object(sync.sys, "argv", ["sync", *args]):
                with redirect_stdout(out), redirect_stderr(err):
                    self.assertEqual(sync.main(), code, err.getvalue())
        return (err if code else out).getvalue()

    def seed(self):
        (self.remote / sync.FILE).write_bytes(SEED.encode())
        self.git(self.remote, "commit", "-qam", "fixtures")
        self.git(self.local, "pull", "--ff-only", "-q")

    def test_maintenance_preview_exact_change_and_history(self):
        self.seed()
        preview = self.cli("--preview", data=json.dumps(MERGE, ensure_ascii=False))
        self.assertIn("- " + FIRST + " " + sync.line(ROW), preview)
        self.assertIn("- " + LAST + " " + sync.line(RESET), preview)
        self.assertIn("+ " + sync.line(MERGED), preview)
        self.assertIn(KEEP["when"], preview)
        self.assertNotIn(sync.line(KEEP), preview)
        digest = preview.splitlines()[-1]
        catalog = hashlib.sha256(SEED.encode()).hexdigest()[:16]
        self.assertIn("--distinct " + catalog, preview)
        with self.assertRaisesRegex(sync.Stop, "经验目录"):
            sync.sync(MERGE, digest)
        with self.assertRaisesRegex(sync.Stop, "重新预览"):
            sync.sync(dict(MERGE, row=dict(MERGED, check="另换说法")), digest, catalog)
        self.assertFalse(self.github_calls)
        current = SEED
        for proposal, distinct in ((MERGE, catalog),
                                   (dict(op="revise", ids=[MIDDLE], row=dict(KEEP, check="核对页码")), None),
                                   (dict(op="retire", ids=[MIDDLE]), None)):
            before = self.git(self.remote, "rev-parse", "HEAD")
            digest = sync.sync(proposal).splitlines()[-1]
            result = sync.sync(proposal, digest, distinct)
            current, action = sync.revise(current, proposal)
            self.assertIn(action, result)
            self.assertIn(action, sync.git("log", "-1", "--format=%s"))
            self.assertEqual(self.git(self.remote, "rev-parse", "HEAD~"), before)
            self.assertEqual(self.git(self.remote, "diff", "--name-only", before, "HEAD"), sync.FILE)
            for target in (self.local, self.remote):
                self.assertEqual((target / sync.FILE).read_bytes(), current.encode())
            self.assertFalse(sync.receipt_file().exists())
        self.assertEqual(sync.run("git", "show", f"HEAD~3:{sync.FILE}"), SEED.encode())
        self.assertEqual(self.github_calls.count("graphql"), 3)
        with self.assertRaises(sync.Stop):
            sync.sync(proposal, digest)
        self.assertEqual(self.github_calls.count("graphql"), 3)

    def test_equal_bytes_do_not_transfer_review_between_merge_and_retirement(self):
        self.seed()
        merge = dict(MERGE, row=ROW)
        retire = dict(op="retire", ids=[LAST])
        self.assertEqual(sync.revise(SEED, merge)[0], sync.revise(SEED, retire)[0])
        digest = sync.sync(merge).splitlines()[-1]
        with self.assertRaisesRegex(sync.Stop, "重新预览"):
            sync.sync(retire, digest)
        self.assertFalse(self.github_calls)

    def test_equal_bytes_with_a_different_action_cannot_confirm_a_lost_receipt(self):
        self.seed()
        merge = dict(MERGE, row=ROW)
        digest = sync.sync(merge).splitlines()[-1]

        def different_action(*args, data=None):
            if "graphql" in args:
                body = json.loads(data)
                body["variables"]["input"]["message"]["headline"] = "淘汰通用检查「重置入口时」"
                data = json.dumps(body).encode()
            return self.transport(*args, data=data)

        with patch.object(sync, "run", side_effect=different_action), self.assertRaises(sync.Stop):
            sync.sync(merge, digest)
        with self.assertRaisesRegex(sync.Stop, "待查"):
            sync.recover()
        self.assertTrue(sync.receipt_file().exists())
        self.assertEqual((self.local / sync.FILE).read_bytes(), SEED.encode())
        self.assertEqual(self.github_calls.count("graphql"), 1)

    def test_retirement_review_expires_when_old_check_changes_without_a_new_id(self):
        self.seed()
        retire = dict(op="retire", ids=[FIRST])
        digest = sync.sync(retire).splitlines()[-1]
        changed = SEED.replace(ROW["verify"], "有新边界")
        (self.local / sync.FILE).write_bytes(changed.encode())
        self.git(self.local, "commit", "-qam", "amended boundary")
        with self.assertRaisesRegex(sync.Stop, "重新预览"):
            sync.sync(retire, digest)
        self.assertFalse(self.github_calls)

    def test_single_file_roundtrip_and_repeat(self):
        digest = self.preview()
        self.assertFalse(self.github_calls)
        result = sync.sync(ROW, digest)
        self.assertIn(self.git(self.remote, "rev-parse", "HEAD"), result)
        self.assertEqual(self.git(self.remote, "rev-parse", "HEAD"),
                         self.git(self.local, "rev-parse", "HEAD"))
        self.assertEqual(self.git(self.remote, "diff", "--name-only", "HEAD~", "HEAD"), sync.FILE)
        self.assertEqual(self.git(self.local, "status", "--porcelain"), "")
        self.assertIn("无需提交", sync.sync(ROW))
        self.assertEqual(self.github_calls, ["user", "repos/Owner/product-doctor/git/ref/heads/main", "graphql"])

    def test_revoked_wrong_scope_and_changed_payload(self):
        digest = self.preview()
        with self.assertRaises(sync.Stop):
            sync.sync(dict(ROW, check="这次内容与上次不同"), digest)
        for k, v in (("branch", "other"), ("checkout", "somewhere"), ("scope", "all"),
                     ("repository", "Other/product-doctor")):
            with self.subTest(k=k), patch.dict(self.settings, {k: v}):
                self.save_settings()
                with self.assertRaises(sync.Stop):
                    sync.sync(ROW, digest)
        self.policy.rename(self.policy.with_suffix(".off"))
        with self.assertRaises(sync.Stop):
            sync.sync(ROW, digest)
        self.assertFalse(self.github_calls)

    def test_disabled_and_conflicting_settings_never_enable_sync(self):
        self.policy.unlink()
        self.assertIn("未启用", self.cli("--status", code=1))
        for text in (json.dumps(dict(self.settings, enabled=False)),
                     json.dumps(dict(self.settings, expires="2000-01-01")),
                     '{"scope":"off",' + json.dumps(self.settings)[1:]):
            self.policy.write_text(text, encoding="utf-8")
            self.cli("--preview", data=json.dumps(ROW), code=1)
        self.assertFalse(self.github_calls)
        self.assertFalse(sync.receipt_file().exists())

    def test_unrelated_staged_file_and_wrong_origin(self):
        digest = self.preview()
        with patch.object(self, "origin", "https://example.test/Owner/product-doctor.git"):
            with self.assertRaises(sync.Stop):
                sync.sync(ROW, digest)
        (self.local / "unrelated.txt").write_text("Private", encoding="utf-8")
        self.git(self.local, "add", "unrelated.txt")
        with self.assertRaises(sync.Stop):
            sync.sync(ROW, digest)
        self.assertFalse(self.github_calls)
        self.assertEqual(self.git(self.local, "diff", "--cached", "--name-only"), "unrelated.txt")

    def test_different_account_no_mutation(self):
        self.login = "Other"
        with self.assertRaises(sync.Stop):
            sync.sync(ROW, self.preview())
        self.assertEqual(self.github_calls, ["user"])

    def test_unpublished_commit_cannot_leave_machine(self):
        fp = self.local / sync.FILE
        fp.write_bytes(b"Local-only information\n" + fp.read_bytes())
        self.git(self.local, "commit", "-qam", "local only")
        with self.assertRaisesRegex(sync.Stop, "基线"):
            sync.sync(ROW, self.preview())
        self.assertNotIn("graphql", self.github_calls)

    def test_revocation_while_checking_remote(self):
        def revoke(*args, data=None):
            result = self.transport(*args, data=data)
            if "repos/Owner/product-doctor/git/ref/heads/main" in args:
                self.policy.rename(self.policy.with_suffix(".off"))
            return result
        with patch.object(sync, "run", side_effect=revoke), self.assertRaises(sync.Stop):
            sync.sync(ROW, self.preview())
        self.assertNotIn("graphql", self.github_calls)

    def test_revocation_before_sending_the_write(self):
        def revoke(_fd):
            self.policy.rename(self.policy.with_suffix(".off"))

        with patch.object(sync.os, "fsync", side_effect=revoke), self.assertRaises(sync.Stop):
            sync.sync(ROW, self.preview())
        self.assertNotIn("graphql", self.github_calls)
        self.assertEqual((self.remote / sync.FILE).read_bytes(), TABLE.encode())

    def test_remote_moves_after_preflight(self):
        def move(*args, data=None):
            result = self.transport(*args, data=data)
            if "repos/Owner/product-doctor/git/ref/heads/main" in args:
                self.git(self.remote, "commit", "-q", "--allow-empty", "-m", "race")
            return result
        with patch.object(sync, "run", side_effect=move), self.assertRaisesRegex(sync.Stop, "stale remote"):
            sync.sync(ROW, self.preview())
        self.assertEqual((self.remote / sync.FILE).read_bytes(), TABLE.encode())
        self.assertIn("待查提交", self.cli("--status"))
        with self.assertRaisesRegex(sync.Stop, "not-applied"):
            sync.recover()
        attempt = json.loads(sync.receipt_file().read_bytes())["attempt"]
        self.assertIn("未生效", self.cli("--recover", "--not-applied", attempt))
        self.assertEqual(self.github_calls.count("graphql"), 1)

    def test_concurrent_change_does_not_overwrite(self):
        digest = self.preview()
        self.git(self.remote, "commit", "-q", "--allow-empty", "-m", "concurrent")
        with self.assertRaisesRegex(sync.Stop, "基线"):
            sync.sync(ROW, digest)
        self.assertEqual((self.remote / sync.FILE).read_bytes(), TABLE.encode())

    def test_switching_branch_during_fetch_does_not_merge(self):
        def switch(*args, data=None):
            result = self.transport(*args, data=data)
            if args[:2] == ("git", "fetch"):
                self.git(self.local, "switch", "-qc", "elsewhere")
            return result
        with patch.object(sync, "run", side_effect=switch), self.assertRaisesRegex(sync.Stop, "勿重复提交"):
            sync.sync(ROW, self.preview())
        self.assertEqual(self.git(self.local, "branch", "--show-current"), "elsewhere")
        self.assertEqual((self.local / sync.FILE).read_bytes(), TABLE.encode())

    def test_lost_acknowledgement_no_second_commit(self):
        digest = self.preview()
        with patch.object(sync, "run", side_effect=self.lost_ack):
            with self.assertRaises(TimeoutError):
                sync.sync(ROW, digest)
        self.assertEqual(self.git(self.remote, "rev-list", "--count", "HEAD"), "2")
        self.assertTrue(sync.receipt_file().exists())
        with self.assertRaisesRegex(sync.Stop, "recover"):
            sync.sync(ROW, digest)
        self.assertIn(self.git(self.remote, "rev-parse", "HEAD"), sync.recover())
        self.assertFalse(sync.receipt_file().exists())
        self.assertIn("没有待查", sync.recover())
        self.assertIn("无需提交", sync.sync(ROW))
        self.assertEqual(self.git(self.remote, "rev-list", "--count", "HEAD"), "2")
        self.assertEqual(self.github_calls.count("graphql"), 1)

    def test_recover_exact_merge_but_do_not_pull_later_changes(self):
        self.seed()
        digest = sync.sync(MERGE).splitlines()[-1]
        catalog = hashlib.sha256(SEED.encode()).hexdigest()[:16]
        with patch.object(sync, "run", side_effect=self.lost_ack), self.assertRaises(TimeoutError):
            sync.sync(MERGE, digest, catalog)
        target = self.git(self.remote, "rev-parse", "HEAD")
        (self.remote / "later").write_bytes(b"unrelated")
        self.git(self.remote, "add", "later")
        self.git(self.remote, "commit", "-qm", "later work")
        attempt = json.loads(sync.receipt_file().read_bytes())["attempt"]
        status = self.cli("--recover", "--not-applied", attempt)
        self.assertIn(target, status)
        self.assertIn("后续提交", status)
        self.assertEqual(self.git(self.local, "rev-parse", "HEAD"), target)
        self.assertFalse((self.local / "later").exists())
        self.assertFalse(sync.receipt_file().exists())
        self.assertEqual(self.github_calls.count("graphql"), 1)

    def test_timeout_does_not_imply_failure_or_authorize_a_second_request(self):
        def disconnect(*args, data=None):
            if "graphql" in args:
                self.github_calls.append("graphql")
                raise TimeoutError()
            return self.transport(*args, data=data)

        digest = self.preview()
        with patch.object(sync, "run", side_effect=disconnect), self.assertRaises(TimeoutError):
            sync.sync(ROW, digest)
        receipt = sync.receipt_file()
        original = receipt.read_bytes()
        self.assertNotIn(ROW["when"], json.dumps(json.loads(original), ensure_ascii=False))
        self.policy.rename(self.policy.with_suffix(".off"))
        with self.assertRaises(sync.Stop):
            sync.recover()
        self.assertEqual(self.github_calls[-1], "graphql")
        self.save_settings()
        for wrong in (None, "0" * 64):
            with self.assertRaisesRegex(sync.Stop, "not-applied"):
                sync.recover(wrong)
            with self.assertRaisesRegex(sync.Stop, "recover"):
                sync.sync(ROW, digest)
        self.assertEqual(receipt.read_bytes(), original)
        self.assertEqual(self.github_calls.count("graphql"), 1)
        self.assertIn("未生效", sync.recover(json.loads(original)["attempt"]))
        self.assertEqual(self.github_calls.count("graphql"), 1)
        self.assertFalse(receipt.exists())
        sync.sync(ROW, self.preview())
        self.assertEqual(self.git(self.remote, "rev-list", "--count", "HEAD"), "2")
        self.assertEqual(self.github_calls.count("graphql"), 2)

    def lost_ack(self, *args, data=None):
        result = self.transport(*args, data=data)
        if "graphql" in args:
            raise TimeoutError()
        return result
