"""Offline checks. Run from the repository root with python -B -m unittest discover -s tests."""
import json
import os
import posixpath
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from package_skill import build, NAME, ROOT, VERSION


class SetupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "User 甲"
        self.codex = self.home / ".codex"
        self.skills = self.home / ".agents/skills"
        self.rule = self.codex / "AGENTS.md"
        self.archive = build(self.home)
        with ZipFile(self.archive) as archive:
            archive.extractall(self.skills)

    def enable(self, *args, expected=0, encoding="utf-8"):
        result = subprocess.run(
            [sys.executable, "-B", str(self.skills / NAME / "scripts/enable.py"), *args],
            env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                     CODEX_HOME=str(self.codex), PYTHONIOENCODING=encoding),
            cwd=self.home, capture_output=True, encoding=encoding, timeout=15,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def test_check_only_then_setup_twice(self):
        self.enable(expected=1)
        self.assertFalse(self.rule.exists())
        self.enable("--apply")
        data = self.rule.read_bytes()
        self.assertIn(b"~/.agents/skills/product-doctor/SKILL.md", data)
        self.assertIn(data.decode().strip().replace("~/.agents/", "~/.codex/"),
                      (ROOT / "INSTALL.md").read_text(encoding="utf-8"))
        self.enable("--apply")
        self.enable()
        self.assertEqual(data, self.rule.read_bytes())

    def test_previous_default_still_routes_without_rewriting(self):
        self.codex.mkdir()
        data = (
            "# personal instructions\r\n<!-- product-doctor:begin -->\r\n"
            "仅在软件或技能的规划、开发、修复、体验审查、验收和进度纠偏时，先读 `~/.agents/skills/product-doctor/SKILL.md`，本轮已读可沿用。先查已有决定和旧错。新工具、技能、重要功能或选型先查本地、网上同类方案和 GitHub，遵守联网限制。先框架后细节。只问或只审查就不改动。获准开发后逐项完成逻辑、相关 UI/UX 和实测。纠正后改进下次检查。\r\n"
            "<!-- product-doctor:end -->\r\n# more instructions"
        ).encode("utf-8-sig")
        self.rule.write_bytes(data)
        self.enable()
        self.enable("--apply")
        self.assertEqual(self.rule.read_bytes(), data)
        for changed in (data.replace(b"UI/UX", b"custom"), data + b"\nproduct-doctor/SKILL.md"):
            with self.subTest():
                self.rule.write_bytes(changed)
                self.enable("--apply", expected=2)
                self.assertEqual(self.rule.read_bytes(), changed)

    def test_documented_example_is_not_active_guidance(self):
        self.enable("--apply")
        rule = self.rule.read_bytes()
        for fence in (b"```", b"~~~~"):
            for data in (fence + b"markdown\n" + rule + fence, b"# draft\n" + fence):
                with self.subTest(data=data[:12]):
                    self.rule.write_bytes(data)
                    self.enable(expected=2)
                    self.enable("--apply", expected=2)
                    self.assertEqual(self.rule.read_bytes(), data)
            self.rule.write_bytes(fence + b"\nother\n" + fence + b"\n" + rule)
            self.enable()

    def test_preserve_other_guidance_and_respect_override(self):
        self.codex.mkdir()
        self.rule.write_bytes(b"untouched")
        override = self.codex / "AGENTS.override.md"
        previous = b"\xef\xbb\xbf# notes\r\ncustom"
        override.write_bytes(previous)
        self.enable("--apply")
        data = override.read_bytes()
        self.assertTrue(data.startswith(previous + b"\r\n\r\n"))
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        self.assertEqual(self.rule.read_bytes(), b"untouched")
        self.enable()
        self.assertEqual(override.read_bytes(), data)

    def test_default_codex_home_and_documented_rule(self):
        self.skills = self.codex / "skills"
        (self.home / ".agents").rename(self.codex)
        self.enable("--apply")
        actual = self.rule.read_text(encoding="utf-8").strip()
        self.assertIn(actual, (ROOT / "INSTALL.md").read_text(encoding="utf-8"))

    def test_custom_codex_home_and_legacy_location(self):
        self.codex = self.home / "Codex 乙"
        self.skills = self.codex / "skills"
        (self.home / ".agents").rename(self.codex)
        self.enable("--apply")
        data = (self.codex / "AGENTS.md").read_bytes()
        self.assertIn(b"$CODEX_HOME/skills/product-doctor/SKILL.md", data)
        self.assertFalse(self.rule.exists())

    def test_duplicate_and_incomplete_installations_refused(self):
        with ZipFile(self.archive) as archive:
            archive.extractall(self.codex / "skills")
        self.enable("--apply", expected=2)
        self.assertFalse(self.rule.exists())
        (self.codex / "skills").rename(self.codex / "inactive")
        for name in ("development.md", "progress.md", "review.md", "lessons.md", "corrections.md",
                     "verified-push.md", "github-writing.md"):
            with self.subTest(name=name):
                ref = self.skills / NAME / "references" / name
                missing = self.skills / NAME / "missing"
                ref.rename(missing)
                self.enable("--apply", expected=2)
                self.assertFalse(self.rule.exists())
                missing.rename(ref)

    def test_each_distributed_file_is_checked_by_the_installer(self):
        from scripts.manifest import FILES
        self.enable("--apply")
        original = self.rule.read_bytes()
        for name in FILES:
            with self.subTest(name=name):
                file = self.skills / NAME / name
                data = file.read_bytes()
                try:
                    file.unlink()
                    self.enable(expected=2)
                finally:
                    file.write_bytes(data)
        self.assertEqual(original, self.rule.read_bytes())
        self.enable()

    def test_preserve_conflicts(self):
        self.codex.mkdir()
        for data in (b"custom <!-- product-doctor:begin -->", b"develop-software/SKILL.md",
                     b"product-doctor/SKILL.md", b"\xff\xfe#\x00"):
            with self.subTest(data=data):
                self.rule.write_bytes(data)
                self.enable("--apply", expected=2)
                self.assertEqual(self.rule.read_bytes(), data)

    def test_redirected_windows_output(self):
        self.enable("--apply", encoding="cp1252")
        data = self.rule.read_bytes()
        self.enable(encoding="cp1252")
        self.assertEqual(data, self.rule.read_bytes())

    def test_windows_paths_and_mixed_old_rules(self):
        self.enable("--apply")
        managed = self.rule.read_bytes()
        old = rb"C:\Old User\.codex\skills\develop-software\SKILL.md"
        for data in (old, old.lower(), managed + old, old + b"\n" + managed,
                     managed + rb"C:\Old User\.agents\skills\product-doctor\SKILL.md"):
            with self.subTest(data=data):
                self.rule.write_bytes(data)
                self.enable(expected=2)
                self.enable("--apply", expected=2)
                self.assertEqual(data, self.rule.read_bytes())

    def test_archives_are_self_contained(self):
        for plugin in (False, True):
            with ZipFile(build(self.home, plugin)) as z:
                prefix = ("skills/" if plugin else "") + NAME + "/"
                if plugin:
                    metadata = json.loads(z.read(".codex-plugin/plugin.json"))
                    self.assertEqual(metadata["version"], VERSION)
                    self.assertEqual(metadata["skills"], "./skills/")
                self.assertIsNone(z.testzip())
                self.assertIn(prefix + "references/github-build-or-reuse/LICENSE", z.namelist())
                self.assertIn(prefix + "scripts/progress.py", z.namelist())
                self.assertIn(prefix + "scripts/verified_push.py", z.namelist())
                self.assertIn(prefix + "references/verified-push.md", z.namelist())
                self.assertIn(prefix + "references/github-writing.md", z.namelist())
                self.assertFalse(any(name.endswith(("/verified-push.json", "/sync.json"))
                                     for name in z.namelist()))
                for name in z.namelist():
                    self.assertNotIn(".git/", name)
                    if not name.endswith(".md"):
                        continue
                    text = z.read(name).decode("utf-8")
                    for link in re.findall(r"\]\(([^)]+)\)", text):
                        target = link.partition("#")[0]
                        if target and "://" not in target:
                            path = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
                            self.assertTrue(path.startswith(prefix))
                            self.assertIn(path, z.namelist())


if __name__ == "__main__":
    unittest.main()
