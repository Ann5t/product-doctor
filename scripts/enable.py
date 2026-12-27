"""Opt in to Product Doctor for development tasks in this user's Codex sessions."""
import argparse
import os
import re
import sys
from pathlib import Path

START = "<!-- product-doctor:begin -->"
END = "<!-- product-doctor:end -->"
PRIORITY = "先看实际结果，走偏就改，达标就接下一项，约定做完就交付。"
ROUTING = "普通问答跳过开发流程。已有项目先接续，新项目先调研和对齐需求。"


def guidance(skill):
    return (
        f"{START}\n"
        f"仅在软件或技能的规划、开发、修复、体验审查、验收和进度纠偏时，先读 `{skill}`，本轮已读可沿用。"
        f"{ROUTING}先查已有决定和旧错。新工具、技能、重要功能或选型先查本地、网上同类方案和 GitHub，遵守联网限制。"
        "先框架后细节。只问或只审查就不改动。获准开发后逐项完成逻辑、相关 UI/UX 和实测。"
        f"{PRIORITY}纠正后改进下次检查。\n"
        f"{END}\n"
    )


def in_fence(text):
    """A rule inside a Markdown example would not be active guidance."""
    fence = ""
    for line in text.splitlines():
        match = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
        if not match:
            continue
        marker, rest = match.groups()
        if not fence:
            fence = marker
        elif marker.startswith(fence) and not rest.strip():
            fence = ""
    return bool(fence)


def locations(home, codex):
    if not codex.is_absolute():
        raise ValueError("CODEX_HOME 必须是绝对路径")
    return {
        home / ".agents": "~/.agents",
        codex: "~/.codex" if codex == home / ".codex" else "$CODEX_HOME",
    }


def check_payload(root):
    try:
        if __package__:
            from .manifest import FILES
        else:
            from manifest import FILES
    except ImportError as exc:
        raise ValueError("缺少安装清单，请补齐技能目录") from exc
    missing = [name for name in FILES if not (root / name).is_file() or not (root / name).stat().st_size]
    if missing:
        raise ValueError("技能资料缺失，请先补齐 " + "、".join(missing))
    return FILES


def configure(root, home, codex, apply=False):
    bases = locations(home, codex)
    paths = [base / "skills/product-doctor" for base in bases]
    matches = [p for p in paths if (p / "SKILL.md").is_file()]
    if len(matches) != 1 or matches[0].resolve() != root.resolve():
        raise ValueError("请先确认只有一份用户级 product-doctor，并从该目录运行")
    check_payload(root)
    skill = bases[matches[0].parent.parent] + "/skills/product-doctor/SKILL.md"
    return configure_guidance(codex, skill, apply)


def configure_guidance(codex, skill, apply=False):
    rule = guidance(skill)
    override = codex / "AGENTS.override.md"
    target = override if override.is_file() and override.read_bytes().strip() else codex / "AGENTS.md"
    if target.is_symlink() or (target.exists() and (not target.is_file() or target.stat().st_nlink > 1)):
        raise ValueError(f"{target} 需要手动检查，不会写入")
    data = target.read_bytes() if target.exists() else b""
    old = data.decode("utf-8-sig").replace("\r\n", "\n")
    configured = START in old or END in old
    before = old.partition(START)[0]
    if in_fence(before) or (configured and before and not before.endswith("\n")):
        raise ValueError(f"{target} 的指引位置有歧义，请核对代码示例和独立段落")
    # Earlier installations already load the updated skill. Never rewrite their guidance.
    earlier = rule.replace(ROUTING, "").rstrip()
    accepted = (rule.rstrip(), earlier, earlier.replace(PRIORITY, ""))
    active = next((block for block in accepted if block in old), None)
    if configured and not (old.count(START) == old.count(END) == 1 and active):
        raise ValueError(f"{target} 中已有不同的规则，请对照 INSTALL.md 手动合并")
    other = (old.replace(active, "") if active else old).replace("\\", "/").casefold()
    if "product-doctor/skill.md" in other or "develop-software/skill.md" in other:
        raise ValueError(f"{target} 中已有开发指引，请保留自定义内容并手动合并")
    if configured:
        return target, "已配置"
    if not apply:
        return target, "未配置"
    codex.mkdir(parents=True, exist_ok=True)
    newline = "\r\n" if b"\r\n" in data else "\n"
    block = (("\n" if old.endswith("\n") else "\n\n") if old else "") + rule
    with target.open("a+b") as f:
        f.seek(0)
        if f.read() != data:
            raise ValueError("配置已变更，请重新检查")
        f.write(block.replace("\n", newline).encode("utf-8"))
    return target, "已追加"


def main():
    # Redirected Windows output can default to a code page without Chinese.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--apply", action="store_true", help="追加默认指引，省略时仅检查")
    args = cli.parse_args()
    home = Path.home()
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    try:
        path, status = configure(Path(__file__).resolve().parent.parent, home, codex, args.apply)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2
    print(status, path)
    return 1 if status == "未配置" else 0


if __name__ == "__main__":
    sys.exit(main())
