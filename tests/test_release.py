"""All side effects are confined to a temporary checkout and a simulated GitHub repository."""
from copy import deepcopy
import hashlib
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
from scripts import verified_release as vr


class PolicyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "用户 乙"
        self.config = self.home / "product-doctor"
        self.skill = self.home / "skills/product-doctor"
        with ZipFile(build(self.home)) as archive:
            archive.extractall(self.home / "skills")
        self.policy = self.config / "verified-release.json"

    def cli(self, *args, code=0):
        out = subprocess.run([sys.executable, "-B", self.skill / "scripts/verified_release.py", *args],
                             cwd=self.home, env=dict(os.environ, CODEX_HOME=str(self.home)),
                             timeout=12, capture_output=True, encoding="utf-8")
        self.assertEqual(out.returncode, code, out.stderr)
        return out.stdout

    def test_independent_opt_in_upgrade_and_revoke(self):
        self.config.mkdir()
        for name in ("verified-push.json", "sync.json"):
            (self.config / name).write_bytes(b'{"preserve":true}')
        self.cli("--status", code=1)
        self.assertFalse(self.policy.exists())
        self.cli("--enable", "Org/App", "org/app", "org/two")
        orig = self.policy.read_bytes()
        self.assertEqual(json.loads(orig)["repositories"], ["org/app", "org/two"])
        self.assertEqual(json.loads(orig)["channel"], "preview")
        self.cli("--enable", "org/two", "org/app")
        self.cli("--enable", "all", code=2)
        self.cli("--enable", "org/app", "org/two", "--channel", "stable", code=2)
        self.assertEqual(self.policy.read_bytes(), orig)
        with ZipFile(build(self.home)) as archive:
            archive.extractall(self.home / "skills")
        self.assertIn("预览版", self.cli("--status"))
        self.cli("--disable")
        self.cli("--status", code=1)
        self.cli("--enable", "all", "--channel", "stable")
        self.assertIn("正式版", self.cli("--status"))
        self.cli("--disable")
        for name in ("verified-push.json", "sync.json"):
            self.assertEqual((self.config / name).read_bytes(), b'{"preserve":true}')

    def test_bad_permissions_cannot_expand_scope(self):
        for name in ("owner/*", "repo", "a/b/c", "a/..", "../b", "a/b.git"):
            self.cli("--enable", name, code=2)
        self.cli("--enable", "all")
        data = self.policy.read_text(encoding="utf8")
        for text in ("{", data.replace("preview", "stable?"), '{"channel":"stable",' + data[1:],
                     data.replace("verified-release", "verified-push"), data.replace("main", "develop")):
            self.policy.write_text(text, encoding="utf8")
            self.cli("--status", code=2)
        self.policy.write_text(data, encoding="utf8")
        moved = self.skill.with_name("other")
        self.skill.rename(moved)
        self.skill = moved
        self.cli("--status", code=2)
        self.cli("--disable")
        self.assertFalse(self.policy.exists())


class FakeHub:
    def __init__(self, sha):
        self.main = sha
        self.tag = self.draft = None
        self.events = []
        self.upload_hook = None

    def api(self, repo, endpoint="", method="GET", payload=None):
        assert repo == "studio/player"
        if endpoint == "":
            return dict(full_name=repo, default_branch="main")
        if endpoint.startswith("/git/ref/"):
            return {"object": dict(type="commit", sha=self.main if "heads/" in endpoint else self.tag)}
        if method == "POST":
            assert endpoint == "/releases" and not self.draft
            self.events.append("draft")
            self.draft = dict(payload, id=19, author={"id": 31}, html_url="https://github.com/studio/player/releases/tag/test",
                              assets=[])
        else:
            assert endpoint == "/releases/19"
            if method == "PATCH":
                assert payload["draft"] is False and self.draft["draft"]
                self.events.append("publish:" + payload["make_latest"])
                self.tag = self.draft["target_commitish"]
                self.draft["draft"] = False
        return deepcopy(self.draft)

    def gh(self, *args, payload=None):
        if "--paginate" in args:
            return json.dumps([[self.draft]] if self.draft else [[]]).encode()
        if "user" in args:
            return b"31"
        filename = args[args.index("--input") + 1]
        assert "https://uploads.github.com/repos/studio/player/releases/19/assets?name=" + Path(filename).name in args
        assert "Content-Length: " + str(Path(filename).stat().st_size) in args
        assert self.draft["draft"]
        path = Path(filename)
        self.events.append(path.name)
        if self.upload_hook:
            self.upload_hook(path)
        self.draft["assets"].append(dict(name=path.name, state="uploaded",
                                         digest="sha256:" + vr.digest(path)))
        return b""


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        area = Path(tmp.name).resolve()
        self.root = area / "checkout"
        self.root.mkdir()
        self.files = [area / "app.zip", area / "app.apk"]
        self.notes = area / "notes.md"
        self.notes.write_text("新版本", encoding="utf8")
        for f in self.files:
            f.write_bytes(f.name.encode())
        self.sha = "a" * 40
        self.expected = ["Studio/Player", self.sha, "v1.2.3-preview.1"]
        self.hub = FakeHub(self.sha)
        self.remote = "https://github.com/studio/player.git"
        self.dirty = ""
        for obj, name, func in [(vr, "api", self.hub.api), (vr, "gh", self.hub.gh),
                                (vr.vcs, "git", self.git), (vr, "policy_file", lambda: area / "consent")]:
            hook = patch.object(obj, name, func)
            hook.start()
            self.addCleanup(hook.stop)
        vr.configure(["studio/player"])
        self.pin = json.loads(self.run_step("plan"))["reviewed"]

    def git(self, root, cmd, *args):
        return {"remote": self.remote, "status": self.dirty, "ls-remote": self.hub.tag or "",
                "rev-parse": str(root) if args[0] == "--show-toplevel" else self.sha}[cmd]

    def run_step(self, action="publish", resume=None):
        return vr.release(action, self.root, "origin", self.expected, "Player", self.notes,
                          self.files, getattr(self, "pin", None), resume)

    def test_snapshot_dry_run_and_idempotent_publication(self):
        self.assertFalse(self.hub.events)
        seen = []
        self.hub.upload_hook = lambda p: seen.append(p.read_bytes())
        self.run_step()
        before = self.hub.events[:]
        self.assertEqual(before, ["draft", vr.SUMS, "app.apk", "app.zip", "publish:false"])
        for f in self.files:
            self.assertIn(hashlib.sha256(f.read_bytes()).hexdigest().encode(), seen[0])
        self.run_step("verify")
        self.run_step()
        self.assertEqual(before, self.hub.events)
        self.hub.tag = "3" * 40
        with self.assertRaises(vr.Stop):
            self.run_step("verify")

    def test_release_receipt_is_not_completion(self):
        self.run_step()
        args = ["verified_release.py", "--verify", str(self.root), "--expected", *self.expected,
                "--title", "Player", "--notes", str(self.notes)]
        for asset in self.files:
            args.extend(["--asset", str(asset)])
        with patch.dict(os.environ, CODEX_HOME=str(self.root.parent/"home")), patch.object(sys,"argv",args):
            progress.ledger(self.root, "iteration", 0, dict(goal="目标", source="任务",
                            items={"next":{"kind":"must","accept":"私人内容"}}))
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                self.assertEqual(vr.main(), 0)
            self.assertIn(self.sha, out.getvalue())
            self.assertIn("待验 1", err.getvalue())
            self.assertNotIn("私人", out.getvalue()+err.getvalue())
            self.assertEqual(progress.ledger(self.root, "iteration")["action"], "work")

    def test_stable_requires_its_own_setting_and_tag(self):
        self.expected[2] = "v1.2.3"
        with self.assertRaises(vr.Stop):
            self.run_step("plan")
        vr.configure(disable=True)
        vr.configure(["studio/player"], "stable")
        self.pin = json.loads(self.run_step("plan"))["reviewed"]
        self.run_step()
        self.assertFalse(self.hub.draft["prerelease"])
        self.assertEqual(self.hub.events[-1], "publish:true")

    def test_block_new_content_unapproved_repo_and_preexisting_tag(self):
        for obj, field, other in [(self, "dirty", " M changed"), (self, "remote", "git@github.com:a/b"),
                                  (self.hub, "main", "b" * 40), (self.hub, "tag", "c" * 40),
                                  (self, "pin", "wrong")]:
            with patch.object(obj, field, other), self.assertRaises(vr.Stop):
                self.run_step()
        for name in ("preview-debug.apk", "key.p12", "app.APK", "SHA256SUMS.txt", "bad.pem.zip"):
            f = self.root.parent / name
            # A differently cased name must be rejected even on a case-insensitive filesystem.
            if not f.exists():
                f.write_bytes(b"test")
            self.files.append(f)
            with self.assertRaises(vr.Stop):
                self.run_step("plan")
            self.files.pop()
        self.files[0].write_bytes(b"replaced")
        with self.assertRaises(vr.Stop):
            self.run_step()
        self.assertFalse(self.hub.events)

    def test_partial_upload_does_not_publish_and_can_resume(self):
        def interrupt(path):
            if path.name == "app.apk":
                raise vr.Stop("network")
        self.hub.upload_hook = interrupt
        with self.assertRaises(vr.Stop):
            self.run_step()
        self.assertTrue(self.hub.draft["draft"])
        self.assertIsNone(self.hub.tag)
        for resume in [None, 20]:
            with self.assertRaises(vr.Stop):
                self.run_step(resume=resume)
        self.hub.upload_hook = None
        self.run_step(resume=19)
        self.assertEqual(self.hub.events.count(vr.SUMS), 1)
        self.assertEqual(self.hub.events.count("draft"), 1)

    def test_interrupted_authority_tampered_asset_and_concurrent_main(self):
        self.hub.upload_hook = lambda _: vr.configure(disable=True)
        with self.assertRaises(vr.Stop):
            self.run_step()
        self.assertEqual(self.hub.events, ["draft", vr.SUMS])
        vr.configure(["studio/player"])
        self.hub.upload_hook = lambda _: setattr(self.hub, "main", "3" * 40)
        with self.assertRaises(vr.Stop):
            self.run_step(resume=19)
        self.assertEqual(self.hub.events, ["draft", vr.SUMS, "app.apk"])
        self.hub.main = self.sha
        self.hub.draft["assets"][0]["digest"] = "sha256:wrong"
        with self.assertRaises(vr.Stop):
            self.run_step(resume=19)
        self.assertTrue(self.hub.draft["draft"])
        self.assertIsNone(self.hub.tag)

    def test_replacement_wrong_publisher_or_newly_published_draft_stops_uploads(self):
        for field, value in [("author", {"id": 32}), ("id", 42), ("draft", False)]:
            self.hub.draft = None
            self.hub.events.clear()
            self.hub.upload_hook = lambda _: self.hub.draft.update({field: value})
            with self.subTest(field=field), self.assertRaises(vr.Stop):
                self.run_step()
            self.assertEqual(self.hub.events, ["draft", vr.SUMS])

    def test_readback_of_published_tag_after_main_moves(self):
        self.run_step()
        self.hub.main = "c" * 40
        self.run_step("verify")
        self.assertEqual(self.hub.events.count("draft"), 1)


if __name__ == "__main__":
    unittest.main()
