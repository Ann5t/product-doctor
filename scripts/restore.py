"""从当前技能目录离线安装开发默认入口和三个访谈技能，可同时恢复私有偏好。"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

if __package__:
    from . import enable
else:
    import enable

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCIES = ("grill-with-docs", "grilling", "domain-modeling")


def payloads():
    # Only the distribution manifest. A checkout may contain local notes and settings.
    main = {name: (ROOT / name).read_bytes() for name in enable.check_payload(ROOT)}
    if "scripts/restore.py" not in main or "scripts/interviews/LICENSE" not in main:
        raise ValueError("安装清单版本不匹配，请使用同一版本的完整包")
    yield "product-doctor", main
    for skill in DEPENDENCIES:
        prefix = "scripts/interviews/" + skill + "/"
        files = {path[len(prefix):].removesuffix(".in"): data
                 for path, data in main.items() if path.startswith(prefix)}
        files["LICENSE"] = main["scripts/interviews/LICENSE"]
        check_dependency(skill, files, ROOT / prefix)
        yield skill, files


def check_dependency(skill, files, directory):
    text = files.get("SKILL.md", b"").decode("utf-8-sig").replace("\r\n", "\n")
    header, _, body = text.removeprefix("---\n").partition("\n---\n")
    name = re.search(r"^name:[ \t]*(.+)$", header, re.M)
    if (not text.startswith("---\n") or not name or name[1].strip().strip("'\"") != skill
            or not re.search(r"^description:[ \t]*\S", header, re.M) or not body.strip()):
        raise ValueError(f"技能入口不完整，请先核对 {directory}")
    for template in ("GLOSSARY-FORMAT.md", "ADR-FORMAT.md"):
        if template in body and not files.get(template):
            raise ValueError(f"技能引用的模板缺失，请先核对 {directory / template}")


def check_existing(directory, files):
    if directory.name == "product-doctor":
        for name, data in files.items():
            local = directory / name
            if (not local.is_file() or
                    local.read_bytes().replace(b"\r\n", b"\n") != data.replace(b"\r\n", b"\n")):
                raise ValueError(f"已有不同的 Product Doctor，请先按 INSTALL.md 核对更新，已保留 {local}")
        return
    # A user's own installation need not be identical to the bundled edition.
    existing = {name: (directory / name).read_bytes() for name in files
                if name.endswith(".md") and (directory / name).is_file()}
    check_dependency(directory.name, existing, directory)


def install(directory, files):
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / directory.name
        for name, data in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        check_existing(stage, files)
        if directory.exists() or directory.is_symlink():
            raise ValueError(f"安装目录已变化，请重新检查 {directory}")
        stage.rename(directory)


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("个人偏好有重复字段")
    return dict(pairs)


def read_preferences(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink > 1:
        raise ValueError(f"请指定独立的个人偏好文件 {path}")
    obj = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if (not isinstance(obj, dict) or set(obj) != {"version", "preferences"}
            or type(obj["version"]) is not int or obj["version"] != 1
            or not isinstance(obj["preferences"], list)
            or not all(isinstance(p, str) and p.strip() and p.encode("utf-8") for p in obj["preferences"])):
        raise ValueError("仅接受版本 1 的个人偏好文字列表，请核对 INSTALL.md，不要包含凭据或授权")
    return obj["preferences"]


def save_preferences(path, items, previous=None):
    data = (json.dumps(dict(version=1, preferences=items), indent=2, ensure_ascii=False) + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if previous is None:
        # Exclusive creation also protects a backup that appeared after the initial check.
        try:
            with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
                out.write(data)
        except FileExistsError:
            if read_preferences(path) != items:
                raise ValueError(f"已保留现有文件，请另选私有备份位置 {path}") from None
    else:
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            stage = Path(tmp) / "preferences.json"
            with stage.open("wb") as out:
                os.chmod(stage, 0o600)
                out.write(data)
            if read_preferences(path) != previous:
                raise ValueError("本机偏好已变化，请重新检查")
            stage.replace(path)
    if read_preferences(path) != items:
        raise ValueError("写入的偏好与预期不符，请核对文件")


def restore(home, codex, args):
    bases = enable.locations(home, codex)
    local = codex / "product-doctor/preferences.json"
    if local.parent.resolve() != codex.resolve() / local.parent.name or local.is_symlink():
        raise ValueError("请核对个人偏好目录和文件，不能使用链接")
    private = args.preferences or args.backup
    if private and (not private.is_absolute() or private.suffix.lower() != ".json"):
        raise ValueError("请指定私有存储中 JSON 文件的绝对路径")
    if args.backup:
        parents = private.resolve().parents
        if (ROOT in parents or any((base / "skills").resolve() in parents for base in bases)
                or local.parent.resolve() in parents or private.parent.resolve() == codex.resolve()):
            raise ValueError("请在技能目录和配置文件之外选择私有备份位置")
        save_preferences(private, read_preferences(local))
        print("仅备份个人偏好", private)
        return 0

    current = read_preferences(local) if local.exists() else None
    merged = list(current or [])
    if private:
        for item in read_preferences(private):
            if item not in merged:
                merged.append(item)
    pending = {}
    for skill, files in payloads():
        paths = [base / "skills" / skill for base in bases]
        found = [path for path in paths if path.exists() or path.is_symlink()]
        if len(found) > 1:
            raise ValueError(f"用户级 {skill} 有多份，请先确认保留哪份")
        dest = found[0] if found else codex / "skills" / skill
        if found:
            check_existing(dest, files)
            print("沿用", dest)
        else:
            if dest.parent.resolve() != codex.resolve() / "skills":
                raise ValueError(f"请先核对技能目录链接 {dest.parent}")
            pending[dest] = files
        if skill == "product-doctor":
            target = dest
    skill_path = bases[target.parent.parent] + "/skills/product-doctor/SKILL.md"
    rule, status = enable.configure_guidance(codex, skill_path)
    import_needed = private is not None and current != merged
    if not args.apply:
        for dest in pending:
            print("待安装", dest)
        print(status, rule)
        if import_needed:
            print("待恢复个人偏好")
        return int(bool(pending) or status == "未配置" or import_needed)

    for dest, files in pending.items():
        install(dest, files)
        print("已安装", dest)
    if import_needed:
        save_preferences(local, merged, current)
        print("已恢复个人偏好", local)
    rule, status = enable.configure(target, home, codex, apply=True)
    print(status, rule)
    print("请重开 Codex。换机后需另行确认凭据和外发授权。")
    return 0


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="执行恢复，省略时仅检查")
    mode.add_argument("--backup", type=Path, help="仅备份个人偏好到指定的私有 JSON 文件")
    cli.add_argument("--preferences", type=Path, help="从指定的私有 JSON 文件恢复个人偏好")
    args = cli.parse_args()
    if args.backup and args.preferences:
        cli.error("请分别执行备份和恢复")
    home = Path.home()
    try:
        codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
        return restore(home, codex, args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
