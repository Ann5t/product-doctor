"""Run the packaged CLI and exercise both Git refs against an offline bare remote."""
import io
from contextlib import redirect_stdout, redirect_stderr
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from scripts import progress
from package_skill import build
from scripts import verified_push as delivery


class ConsentTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "用户 甲"
        self.codex = self.home / "Codex 乙"
        self.area = self.codex / "product-doctor"
        self.file = self.area / "verified-push.json"
        self.skill = self.codex / "skills/product-doctor"
        with ZipFile(build(self.home)) as package:
            package.extractall(self.codex / "skills")
        self.project = self.home / "project"
        self.project.mkdir()

    def cli(self, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-B", str(self.skill / "scripts/verified_push.py"), *args],
            env=dict(os.environ, USERPROFILE=str(self.home), HOME=str(self.home),
                     CODEX_HOME=str(self.codex), PYTHONIOENCODING="cp1252"),
            cwd=self.project, capture_output=True, encoding="utf-8", timeout=15,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_default_install_and_lesson_sync_do_not_grant_delivery(self):
        self.assertIn("未开启", self.cli("--status", expected=1))
        self.assertFalse(self.area.exists())
        self.area.mkdir()
        lessons = self.area / "sync.json"
        lessons.write_bytes(b'{"scope":"reviewed-lessons"}')
        (self.project / self.file.name).write_text(json.dumps(delivery.policy("all")))
        self.cli("--status", expected=1)
        self.cli("--check", str(self.project), expected=2)
        self.assertFalse(self.file.exists())
        self.cli("--enable", "Org/One", "Org/Two")
        data = self.file.read_bytes()
        self.assertEqual(json.loads(data)["repositories"], ["org/one", "org/two"])
        self.cli("--enable", "org/two", "org/one")
        self.cli("--enable", "all", expected=2)
        self.assertEqual(data, self.file.read_bytes())
        self.cli("--disable")
        self.cli("--disable")
        self.assertFalse(self.file.exists())
        self.assertEqual(lessons.read_bytes(), b'{"scope":"reviewed-lessons"}')

    def test_opt_in_survives_same_path_upgrade_only(self):
        self.cli("--enable", "all")
        with ZipFile(build(self.home)) as package:
            package.extractall(self.codex / "skills")
        self.assertIn("全部受托", self.cli("--status"))
        other = self.skill.with_name("relocated")
        self.skill.rename(other)
        self.skill = other
        self.cli("--status", expected=2)
        self.cli("--disable")
        original = other.with_name("product-doctor")
        other.rename(original)
        self.skill = original
        self.cli("--status", expected=1)
        self.assertFalse(self.file.exists())
        self.assertFalse((self.area / "sync.json").exists())

    def test_malformed_scopes_and_wrong_policy_fail_closed(self):
        for bad in ("*", "org/*", "org", "../repo", "other/repo/path", "name/..", "org/repo.git"):
            with self.subTest(bad=bad):
                self.cli("--enable", bad, expected=2)
                self.assertFalse(self.file.exists())
        self.cli("--enable", "all")
        valid = json.loads(self.file.read_bytes())
        for value in ([], dict(valid, scope="reviewed-lessons"), dict(valid, branch="master"),
                      dict(valid, enabled=False), dict(valid, repositories=[])):
            self.file.write_text(json.dumps(value))
            self.cli("--status", expected=2)
        self.file.write_text('{"repositories":[],' + json.dumps(valid)[1:])
        self.cli("--status", expected=2)
        self.file.write_bytes(b"{")
        self.cli("--enable", "all", expected=2)
        self.assertEqual(self.file.read_bytes(), b"{")
        self.cli("--disable")
        self.assertFalse(self.file.exists())
        self.assertEqual(next(self.area.glob("verified-push.disabled-*")).read_bytes(), b"{")


class DeliveryTest(unittest.TestCase):
    branch = "codex/task"
    name = "owner/project"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.root, self.remote = base / "tree", base / "server.git"
        self.file = base / "home/product-doctor/verified-push.json"
        mock = patch.object(delivery, "policy_file", return_value=self.file)
        mock.start()
        self.addCleanup(mock.stop)
        delivery.configure(["Owner/Project"])
        self.real_git = delivery.git
        self.real_git(base, "init", "--bare", "-b", "main", str(self.remote))
        self.real_git(base, "init", "-b", "main", str(self.root))
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("remote", "add", "origin", str(self.remote))
        self.base = self.commit("base")
        self.git("push", "origin", "main")
        self.git("switch", "-c", self.branch)
        self.tip = self.commit("task")
        self.urls = ["https://github.com/Owner/Project.git", "git@github.com:owner/project.git"]
        self.pushes = []
        self.before_push = None
        mock = patch.object(delivery, "git", self.transport)
        mock.start()
        self.addCleanup(mock.stop)
        self.real_run = delivery.run
        mock = patch.object(delivery, "run", self.server)
        mock.start()
        self.addCleanup(mock.stop)

    def git(self, *args):
        return self.real_git(self.root, *args)

    def commit(self, name):
        (self.root / name).write_bytes(b"ok")
        self.git("add", name)
        self.git("commit", "-qm", name)
        return self.git("rev-parse", "HEAD")

    def transport(self, root, *args):
        # Only substitute the URL inspection. Every Git operation stays local.
        if args[:2] == ("remote", "get-url"):
            return self.urls["--push" in args]
        if "push" in args:
            self.pushes.append(args[-1])
        value = self.real_git(root, *args)
        if args[0] == "ls-remote" and self.before_push:
            callback, self.before_push = self.before_push, None
            callback()
        return value

    def server(self, root, *args):
        if args[0] == "git":
            return self.real_run(root, *args)
        self.assertEqual(args, (
            "gh", "api", "--hostname", "github.com", "--method", "PATCH",
            f"repos/{self.name}/git/refs/heads/main", "-f", f"sha={self.tip}",
            "-F", "force=false", "--silent",
        ))
        current = self.real_git(self.remote, "rev-parse", "--verify", "refs/heads/main")
        self.real_git(self.remote, "merge-base", "--is-ancestor", current, self.tip)
        self.real_git(self.remote, "update-ref", "refs/heads/main", self.tip, current)
        self.pushes.append(f"{self.tip}:refs/heads/main")

    def deliver(self, action):
        return delivery.deliver(self.root, "origin", action, self.name, self.branch, self.tip)

    def refs(self):
        return delivery.heads(self.root, "origin", self.branch)

    def test_two_phase_delivery_idempotent_no_unrelated_data(self):
        (self.root / "private").write_bytes(b"local")
        self.git("add", "private")
        self.git("tag", "-a", "keep-local", "-m", "private")
        self.git("config", "push.followTags", "true")
        with self.assertRaises(delivery.Stop):
            self.deliver("merge")
        self.deliver("push")
        self.assertEqual(self.refs(), (self.tip, self.base))
        with self.assertRaises(delivery.Stop):
            self.deliver("verify")
        self.deliver("merge")
        self.deliver("verify")
        self.deliver("push")
        self.deliver("merge")
        self.assertEqual(self.refs(), (self.tip, self.tip))
        self.assertEqual(self.pushes, [f"{self.tip}:refs/heads/{b}" for b in (self.branch, "main")])
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "private")
        self.assertEqual(self.git("ls-remote", "--tags", "origin"), "")
        self.assertNotIn("private", self.real_git(self.remote, "ls-tree", "--name-only", "main"))

    def test_verify_reports_pending_without_marking_complete(self):
        self.deliver("push")
        self.deliver("merge")
        args = ["verified_push.py", "--verify", str(self.root), "--expected",
                self.name, self.branch, self.tip]
        with patch.dict(os.environ, CODEX_HOME=str(self.file.parents[1])), patch.object(sys,"argv",args):
            progress.ledger(self.root, "milestone", 0, dict(goal="私人目标", source="用户", request="验收里程碑",
                            brief={"check":"私人验收内容"},items={"check":{"kind":"core"}}))
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                self.assertEqual(delivery.main(), 0)
            self.assertIn(self.tip, out.getvalue())
            self.assertIn("待验 1", err.getvalue())
            self.assertNotIn("私人", out.getvalue()+err.getvalue())
            self.assertEqual(progress.ledger(self.root, "milestone")["rev"], 1)

    def test_mismatched_remote_or_changed_target(self):
        fetch, push = self.urls
        self.urls = ["https://github.com/owner/project/", "ssh://git@github.com:22/owner/project.git"]
        self.assertEqual(delivery.inspect(self.root, "origin"), (self.name, self.branch, self.tip))
        for urls in ([fetch, "https://github.com/other/project"], [push + "\n" + push, push],
                     ["https://github.com.evil.invalid/owner/project"] * 2,
                     ["https://token@github.com/owner/project"] * 2,
                     ["https://github.com/other/project"] * 2):
            self.urls = urls
            with self.assertRaises(delivery.Stop):
                self.deliver("push")
        self.urls = [fetch, push]
        self.commit("second-session")
        with self.assertRaises(delivery.Stop):
            self.deliver("push")
        self.git("switch", "main")
        with self.assertRaises(delivery.Stop):
            delivery.inspect(self.root, "origin")
        self.assertFalse(self.pushes)

    def test_revocation_and_tip_change_during_remote_read(self):
        self.before_push = lambda: delivery.configure(disable=True)
        with self.assertRaises(delivery.Stop):
            self.deliver("push")
        self.assertFalse(self.pushes)
        delivery.configure(["all"])
        self.before_push = lambda: self.commit("concurrent")
        with self.assertRaises(delivery.Stop):
            self.deliver("push")
        self.assertFalse(self.pushes)
        self.assertEqual(self.refs(), (None, self.base))

    def test_revoked_between_branches(self):
        self.deliver("push")
        delivery.configure(disable=True)
        with self.assertRaises(delivery.Stop):
            self.deliver("merge")
        self.assertEqual(self.refs(), (self.tip, self.base))

    def test_parallel_main_preserved_then_reverify_combined_commit(self):
        self.deliver("push")
        self.git("switch", "main")
        peer = self.commit("peer")
        self.git("switch", self.branch)
        self.before_push = lambda: self.git("push", "origin", "main")
        with self.assertRaises(delivery.Stop):
            self.deliver("merge")
        self.assertEqual(self.refs(), (self.tip, peer))
        self.git("merge", "--no-edit", "main")
        for path in ("task", "peer"):
            self.assertEqual((self.root / path).read_bytes(), b"ok")
        self.tip = self.git("rev-parse", "HEAD")
        self.deliver("push")
        self.deliver("merge")
        self.assertEqual(self.refs(), (self.tip, self.tip))

    def test_missing_main_never_bootstraps(self):
        self.real_git(self.remote, "symbolic-ref", "HEAD", "refs/heads/alternate")
        self.real_git(self.remote, "update-ref", "-d", "refs/heads/main")
        with self.assertRaises(delivery.Stop):
            self.deliver("push")
        self.assertFalse(self.pushes)
        self.assertEqual(self.git("ls-remote", "--heads", "origin"), "")

    def test_non_main_default_is_never_the_development_target(self):
        self.git("push", "origin", "main:refs/heads/production")
        self.real_git(self.remote, "symbolic-ref", "HEAD", "refs/heads/production")
        self.branch = "production"
        self.git("branch", "-m", self.branch)
        with self.assertRaises(delivery.Stop):
            self.deliver("push")
        self.git("remote", "set-head", "origin", "production")
        with self.assertRaises(delivery.Stop):
            delivery.inspect(self.root, "origin")
        self.assertFalse(self.pushes)
        self.assertEqual(self.real_git(self.remote, "rev-parse", "HEAD"), self.base)

    def test_different_upstream_never_creates_a_sibling_branch(self):
        self.git("push", "origin", "main:refs/heads/task-123")
        self.git("branch", "--set-upstream-to=origin/task-123")
        with self.assertRaises(delivery.Stop):
            self.deliver("push")
        self.assertFalse(self.pushes)
        self.assertEqual(self.refs(), (None, self.base))

    def test_main_deleted_after_check_is_not_recreated(self):
        self.deliver("push")
        self.git("push", "origin", "main:refs/heads/production")
        self.real_git(self.remote, "symbolic-ref", "HEAD", "refs/heads/production")
        self.before_push = lambda: self.real_git(self.remote, "update-ref", "-d", "refs/heads/main")
        with self.assertRaises(delivery.Stop):
            self.deliver("merge")
        self.assertEqual(self.git("ls-remote", "origin", "refs/heads/main"), "")

    def test_branch_with_trailing_space_does_not_alias_another_branch(self):
        self.git("branch", "-m", self.branch + "\u00a0")
        with self.assertRaises(delivery.Stop):
            self.deliver("push")
        self.assertFalse(self.pushes)
