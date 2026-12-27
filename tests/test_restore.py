"""Exercise the two shipped restore entry points in disposable user profiles."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from package_skill import build, NAME
from scripts.manifest import FILES


DEPS = {"grill-with-docs", "grilling", "domain-modeling"}
PRIVATE = {"version": 1, "preferences": ["先说验收结果", "再给详细步骤"]}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8-sig"))


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


class RestoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.source = self.unpack()
        self.backup = self.root / "私有 备份/资料.json"
        self.profile("甲")

    def unpack(self, plugin=False):
        dest = self.root / ("插件" if plugin else "独立")
        with ZipFile(build(self.root, plugin=plugin)) as package:
            package.extractall(dest)
        return dest / ("skills" if plugin else "") / NAME

    def profile(self, name, custom=False):
        self.home = self.root / ("用户 " + name)
        self.home.mkdir()
        self.codex = self.home / ("单独目录" if custom else ".codex")
        self.skills = self.codex / "skills"
        self.local = self.codex / "product-doctor/preferences.json"
        self.guide = self.codex / "AGENTS.md"

    def run_cli(self, *args, expected=0, source=None, cwd=None):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                   CODEX_HOME=str(self.codex), PYTHONIOENCODING="utf-8")
        if self.codex.name == ".codex":
            del env["CODEX_HOME"]
        out = subprocess.run(
            [sys.executable, "-B", str((source or self.source) / "scripts/restore.py"), *args],
            env=env, cwd=cwd or self.home, capture_output=True, encoding="utf-8", timeout=20,
        )
        self.assertNotIn("Traceback", out.stderr)
        self.assertEqual(out.returncode, expected, out.stdout + out.stderr)
        return out.stdout + out.stderr

    def test_both_archives_with_and_without_preferences(self):
        write(self.backup, PRIVATE)
        for filename in ("auth.json", "sync.json", "verified-push.json", "verified-release.json"):
            write(self.backup.parent / filename, {"fixture": "not-a-preference"})
        for plugin in (False, True):
            self.source = self.unpack(plugin)
            self.assertEqual(set(snapshot(self.source)), set(FILES))
            self.assertFalse(any(Path(p).name in {f.name for f in self.backup.parent.iterdir()}
                                 | {"preferences.json"} for p in FILES))
            write(self.source / "private-local.json", {"fixture": "not-a-preference"})
            for restore in (False, True):
                with self.subTest(plugin=plugin, restore=restore):
                    self.profile(str((plugin, restore)), custom=plugin)
                    args = ("--preferences", self.backup) if restore else ()
                    self.run_cli(*args, expected=1)
                    self.assertFalse(self.codex.exists())
                    self.run_cli("--apply", *args)
                    self.assertEqual({p.name for p in self.skills.iterdir()}, DEPS | {NAME})
                    self.assertEqual(set(snapshot(self.skills / NAME)), set(FILES))
                    for dep in DEPS:
                        dest = self.skills / dep
                        self.assertIn("name: " + dep, (dest / "SKILL.md").read_text(encoding="utf-8"))
                        self.assertIn(b"Matt Pocock", (dest / "LICENSE").read_bytes())
                        self.assertTrue((dest / "agents/openai.yaml").is_file())
                    for doc in ("GLOSSARY-FORMAT.md", "ADR-FORMAT.md"):
                        self.assertTrue((self.skills / "domain-modeling" / doc).is_file())
                    guide = self.guide.read_text(encoding="utf-8")
                    prefix = "$CODEX_HOME" if plugin else "~/.codex"
                    self.assertIn(prefix + "/skills/product-doctor/SKILL.md", guide)
                    self.assertIn("普通问答跳过开发流程", guide)
                    self.assertIn("已有项目先接续，新项目先调研", guide)
                    if restore:
                        self.assertEqual(json.loads(self.local.read_bytes()), PRIVATE)
                        self.assertEqual(set(snapshot(self.local.parent)), {"preferences.json"})
                    else:
                        self.assertFalse(self.local.exists())
                    first = snapshot(self.home)
                    self.run_cli("--apply", *args)
                    self.run_cli(*args, source=self.skills / NAME)
                    self.assertEqual(snapshot(self.home), first)

    def test_backup_round_trip_only_preferences_across_projects(self):
        write(self.local, PRIVATE)
        for name in ("auth.json", "verified-push.json", "verified-release.json", "sync.json"):
            write(self.local.parent / name, {"unrelated": "synthetic-private"})
        write(self.codex / "product-doctor-state/project.json", {"project": "synthetic-private"})
        before = snapshot(self.home)
        for _ in range(2):
            self.run_cli("--backup", self.backup)
        self.assertEqual(snapshot(self.home), before)
        self.assertEqual(set(snapshot(self.backup.parent)), {self.backup.name})
        self.assertEqual(json.loads(self.backup.read_bytes()), PRIVATE)
        self.profile("另一台电脑", custom=True)
        self.run_cli("--apply", "--preferences", self.backup)
        for name in ("项目甲", "项目乙"):
            project = self.home / name
            write(project / "preferences.json", {"local": "unrelated"})
            before = snapshot(project)
            self.run_cli("--preferences", self.backup, source=self.skills / NAME, cwd=project)
            self.assertEqual(snapshot(project), before)
        self.assertEqual(json.loads(self.local.read_bytes()), PRIVATE)
        self.assertEqual(set(snapshot(self.local.parent)), {"preferences.json"})
        self.assertFalse((self.codex / "product-doctor-state").exists())

    def test_merge_existing_and_preserve_other_settings_and_custom_skills(self):
        write(self.backup, PRIVATE)
        write(self.local, {"version": 1, "preferences": ["本机约定", "先说验收结果"]})
        write(self.local.parent / "sync.json", {"scope": "existing"})
        custom = self.home / ".agents/skills/grilling/SKILL.md"
        custom.parent.mkdir(parents=True)
        data = b"---\r\nname: grilling\r\ndescription: custom\r\n---\r\nold version"
        custom.write_bytes(data)
        self.guide.write_bytes(b"# keep me")
        override = self.codex / "AGENTS.override.md"
        override.write_bytes(b"\xef\xbb\xbf# custom\r\nnotes")
        self.run_cli("--apply", "--preferences", self.backup)
        self.assertEqual(json.loads(self.local.read_bytes())["preferences"],
                         ["本机约定", *PRIVATE["preferences"]])
        self.assertEqual(json.loads((self.local.parent / "sync.json").read_bytes()), {"scope": "existing"})
        self.assertEqual(custom.read_bytes(), data)
        self.assertFalse((self.skills / "grilling").exists())
        self.assertEqual(self.guide.read_bytes(), b"# keep me")
        self.assertTrue(override.read_bytes().startswith(b"\xef\xbb\xbf# custom\r\nnotes\r\n\r\n"))
        skill = self.skills / NAME / "SKILL.md"
        skill.write_bytes(skill.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        first = snapshot(self.home)
        self.run_cli("--apply", "--preferences", self.backup)
        self.assertEqual(snapshot(self.home), first)

    def test_invalid_input_does_not_change_the_profile(self):
        self.run_cli("--apply", "--preferences", self.backup, expected=2)
        self.run_cli("--apply", "--preferences", "relative.json", expected=2)
        for bad in (dict(PRIVATE, token="secret-test"), dict(PRIVATE, sync=True),
                    {"scope": "verified-push"}, {"version": 1, "preferences": [{"token": "secret-test"}]},
                    dict(PRIVATE, version=True), {"version": 1, "preferences": "secret-test"}):
            write(self.backup, bad)
            result = self.run_cli("--apply", "--preferences", self.backup, expected=2)
            self.assertNotIn("secret-test", result)
        self.backup.write_bytes(b'{"version":1,"preferences":[],"preferences":[]}')
        self.run_cli("--apply", "--preferences", self.backup, expected=2)
        self.backup.write_bytes(br'{"version":1,"preferences":["\ud800"]}')
        self.run_cli("--apply", "--preferences", self.backup, expected=2)
        self.assertFalse(self.codex.exists())

    def test_backup_never_replaces_a_file_or_enters_the_installation(self):
        write(self.local, PRIVATE)
        write(self.backup, {"version": 1, "preferences": ["另一个备份"]})
        before = snapshot(self.root)
        for dest in (self.backup, self.source / "copy.json", self.skills / "other/copy.json",
                     self.local.parent / "verified-push.json", self.codex / "auth.json"):
            self.run_cli("--backup", dest, expected=2)
        self.run_cli("--backup", self.backup, "--apply", expected=2)
        self.run_cli("--backup", self.backup, "--preferences", self.backup, expected=2)
        self.assertEqual(snapshot(self.root), before)

    def test_conflicts_preflight_and_recovery(self):
        self.codex.mkdir()
        self.guide.write_bytes(b"custom product-doctor/SKILL.md\n")
        self.run_cli("--apply", expected=2)
        self.assertFalse(self.skills.exists())
        self.guide.write_bytes(b"# keep")
        damaged = self.skills / "domain-modeling"
        damaged.mkdir(parents=True)
        self.run_cli("--apply", expected=2)
        self.assertFalse((self.skills / NAME).exists())
        self.assertEqual(self.guide.read_bytes(), b"# keep")
        damaged.rename(self.home / "saved")
        self.run_cli("--apply")
        for file in (self.skills / NAME / "SKILL.md", self.skills / "domain-modeling/ADR-FORMAT.md"):
            old = file.read_bytes()
            file.write_bytes(b"")
            before = snapshot(self.home)
            self.run_cli("--apply", expected=2)
            self.assertEqual(snapshot(self.home), before)
            file.write_bytes(old)
        self.run_cli()

    def test_repeat_after_partial_install_preserves_old_default_and_local_edits(self):
        self.codex.mkdir()
        installed = self.home / ".agents/skills/product-doctor"
        shutil.copytree(self.source, installed)
        self.run_cli("--apply", source=installed)
        old = self.guide.read_text(encoding="utf-8").replace(
            "普通问答跳过开发流程。已有项目先接续，新项目先调研和对齐需求。", "")
        self.guide.write_bytes(old.encode("utf-8-sig"))
        (self.skills / "grilling").rename(self.home / "saved-copy")
        self.run_cli(expected=1)
        self.run_cli("--apply")
        self.assertTrue((self.skills / "grilling/SKILL.md").exists())
        self.assertFalse((self.skills / NAME).exists())
        self.assertEqual(self.guide.read_bytes(), old.encode("utf-8-sig"))
        (installed / "SKILL.md").write_bytes(b"my local revision")
        before = snapshot(self.home)
        self.run_cli("--apply", expected=2)
        self.assertEqual(snapshot(self.home), before)

    def test_missing_template_and_unrelated_hard_link_do_not_trigger_partial_setup(self):
        dependency = self.source / "scripts/interviews/domain-modeling/SKILL.md.in"
        original = dependency.read_bytes()
        dependency.write_bytes(b"damaged")
        self.run_cli("--apply", expected=2)
        self.assertFalse(self.codex.exists())
        dependency.write_bytes(original)
        self.codex.mkdir()
        unrelated = self.home / "personal-instructions.md"
        unrelated.write_bytes(b"must not change")
        os.link(unrelated, self.guide)
        self.run_cli("--apply", expected=2)
        self.assertEqual(unrelated.read_bytes(), b"must not change")
        self.assertFalse(self.skills.exists())
