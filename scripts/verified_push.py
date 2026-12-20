"""Product Doctor 的本机 Git 交付授权与单仓库交付。由会话决定范围、提交内容和验证结果。"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
MAIN = "main"
REPO = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]+"
GITHUB = re.compile(r"(?:https://github\.com(?::443)?/|git@github\.com:|"
                    r"ssh://git@github\.com(?::22)?/)(" + REPO + r")/?", re.IGNORECASE | re.ASCII)


class Stop(Exception):
    """An actionable refusal without echoing private remote URLs or Git output."""


def user_file(filename, *, directory="product-doctor"):
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    path = home / directory / filename
    if (not home.is_absolute() or path.is_symlink() or path.parent.is_symlink()
            or getattr(path.parent, "is_junction", lambda: False)()
            or (path.exists() and not path.is_file())):
        raise Stop("请检查用户级 Codex 目录和授权文件，不能使用相对路径或链接")
    return path


def policy_file():
    return user_file("verified-push.json")


def repositories(repos):
    if repos != "all":
        if not isinstance(repos, list) or not repos or any(
            not isinstance(name, str) or not re.fullmatch(REPO, name)
            or name.split("/")[1] in {".", ".."} or name.lower().endswith(".git") for name in repos
        ):
            raise Stop("请明确指定 all 或 GitHub 仓库名，如 owner/repo，不带 .git")
        repos = sorted({name.lower() for name in repos})
    return repos


def policy(repos):
    return dict(scope="verified-push", branch=MAIN, checkout=str(ROOT), repositories=repositories(repos))


def read_policy():
    path = policy_file()
    if not path.exists():
        return None

    def unique_fields(pairs):
        if len(dict(pairs)) != len(pairs):
            raise Stop("Git 交付授权存在重复字段")
        return dict(pairs)

    cfg = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    if not isinstance(cfg, dict) or cfg != policy(cfg.get("repositories")):
        raise Stop("Git 交付授权与安装目录或范围不符，请检查用户级配置")
    return cfg


def configure(enable=None, disable=False):
    path = policy_file()
    if disable:
        if path.exists():
            try:
                read_policy()
            except (Stop, ValueError):
                # A moved installation must still be able to revoke a stale grant.
                backup = path.with_suffix(".disabled-" + uuid.uuid4().hex)
                path.rename(backup)
                return f"Product Doctor 内置 Git 自动交付已关闭，失效配置保留在 {backup}"
            path.unlink()
        return "Product Doctor 内置 Git 自动交付已关闭"
    cfg = read_policy()
    if enable:
        wanted = policy("all" if enable == ["all"] else enable)
        if cfg and cfg != wanted:
            raise Stop("已有不同范围的授权，请先停用再重新启用")
        if not cfg:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as out:
                json.dump(wanted, out, ensure_ascii=False, indent=2)
                out.write("\n")
            cfg = read_policy()
    if not cfg:
        return None
    repos = cfg["repositories"]
    scope = "全部受托的 GitHub 项目" if repos == "all" else ", ".join(repos)
    return f"Product Doctor 内置 Git 自动交付已开启，范围为{scope}。验证通过后提交、推送开发分支并合入 main"


def run(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0",
               GH_PROMPT_DISABLED="1")
    try:
        result = subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=120)
    except FileNotFoundError as exc:
        raise Stop(f"未找到 {args[0]}，请检查命令行工具和登录状态") from exc
    if result.returncode:
        raise Stop("Git 操作未确认。核对权限、分支保护、远端进度及网络，先回读再决定是否重试")
    return result.stdout.decode("utf-8").removesuffix("\n").removesuffix("\r")


def git(root, *args):
    return run(root, "git", *args)


def update_main(root, repo, commit):
    # PATCH updates an existing ref only. A normal push could re-create a deleted main.
    run(root, "gh", "api", "--hostname", "github.com", "--method", "PATCH",
        f"repos/{repo}/git/refs/heads/main", "-f", f"sha={commit}", "-F", "force=false", "--silent")


def repository_name(root, remote):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", remote):
        raise Stop("请直接指定已配置的远端名")
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise Stop("请使用任务工作树的根目录")
    repos = set()
    for flags in ((), ("--push",)):
        url = git(root, "remote", "get-url", "--all", *flags, remote)
        match = GITHUB.fullmatch(url)
        if not match:
            raise Stop("需要唯一、无凭据的 GitHub HTTPS 或 SSH 远端")
        name = match[1].removesuffix(".git").lower()
        if name.split("/")[1] in {"", ".", ".."}:
            raise Stop("无效的 GitHub 仓库名")
        repos.add(name)
    if len(repos) != 1:
        raise Stop("读取与推送的仓库不一致")
    return repos.pop()


def repository(root, remote):
    cfg = read_policy()
    if not cfg:
        raise Stop("未授权 Git 自动交付")
    name = repository_name(root, remote)
    if cfg["repositories"] != "all" and name not in cfg["repositories"]:
        raise Stop("该仓库未在 Git 交付授权范围内")
    return name


def inspect(root, remote):
    name = repository(root, remote)
    branch = git(root, "branch", "--show-current")
    default = git(root, "for-each-ref", "--format=%(symref)", f"refs/remotes/{remote}/HEAD")
    if (not branch or branch != branch.strip() or branch in {MAIN, "HEAD"}
            or default == f"refs/remotes/{remote}/{branch}"):
        raise Stop("请在本次任务的独立开发分支操作")
    upstream = git(root, "for-each-ref", "--format=%(upstream)", f"refs/heads/{branch}")
    if upstream and upstream != f"refs/remotes/{remote}/{branch}":
        raise Stop("当前上游与目标不一致，请核对远端并使用与目标同名的任务分支")
    tip = git(root, "rev-parse", "HEAD")
    return name, branch, tip


def heads(root, remote, branch):
    refs = ["refs/heads/" + b for b in (branch, MAIN)]
    output = git(root, "ls-remote", "--symref", remote, "HEAD", *refs)
    found = {ref: oid for oid, ref in (line.split("\t") for line in output.splitlines())}
    if refs[1] not in found:
        raise Stop("远端缺少 main，不会创建主分支")
    default = next((line for line in output.splitlines() if line.startswith("ref: ")), None)
    if not default or default == f"ref: {refs[0]}\tHEAD":
        raise Stop("远端默认分支未确认或与开发分支冲突")
    return found.get(refs[0]), found[refs[1]]


def deliver(root, remote, action, repo, branch, commit):
    """Pin the verified commit. Never push a moving HEAD or force a ref."""
    if action not in {"push", "merge", "verify"}:
        raise Stop("不支持的交付操作")
    expected = (repo.lower(), branch, commit)

    def check():
        if inspect(root, remote) != expected:
            raise Stop("仓库、开发分支或提交已变化，请复核验证结果")

    check()
    dev, main = heads(root, remote, branch)
    if action != "verify":
        if action == "merge" and dev != commit:
            raise Stop("远端开发分支未确认本次提交，不能合并")
        old = dev if action == "push" else main
        if old != commit:
            if old:
                git(root, "merge-base", "--is-ancestor", old, commit)
            check()
            if action == "merge":
                update_main(root, expected[0], commit)
            else:
                git(root, "-c", "push.followTags=false", "push", "--recurse-submodules=no",
                    remote, f"{commit}:refs/heads/{branch}")
            dev, main = heads(root, remote, branch)
    receipt = f"{repo} {branch}={dev or '不存在'} main={main}"
    if dev != commit or (action != "push" and main != commit):
        raise Stop(f"{receipt}。远端与目标提交不一致，请核对实际内容，不要重复提交")
    return receipt


def show_progress(root):
    try:
        if __package__:
            from . import progress
        else:
            import progress
    except ImportError:
        print("未加载本机进度检查，请核对安装和 SQLite 支持。GitHub 回执不受影响。", file=sys.stderr)
        return
    progress.after_delivery(root)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--status", action="store_true", help="只读本机授权，无网络请求")
    mode.add_argument("--enable", nargs="+", metavar="REPO", help="开启，指定 owner/repo 列表或 all")
    mode.add_argument("--disable", action="store_true", help="撤销本机 Git 交付授权")
    for name, help_text in [("check", "仅核对本机授权和工作树"),
                            ("push", "推送已验证提交到开发分支"),
                            ("merge", "将远端 main 快进到已验证提交"),
                            ("verify", "只回读远端两个分支")]:
        mode.add_argument("--" + name, metavar="ROOT", help=help_text)
    parser.add_argument("--remote", default="origin", help="已确认的远端名")
    parser.add_argument("--expected", nargs=3, metavar=("REPO", "BRANCH", "SHA"),
                        help="任务仓库、开发分支和已验证的完整提交号")
    args = parser.parse_args()
    try:
        if args.status or args.enable or args.disable:
            result = configure(args.enable, args.disable)
            if result is None:
                print("Product Doctor 内置 Git 自动交付未开启")
                return 1
            print(result)
        elif args.check is not None:
            print(*inspect(Path(args.check).resolve(), args.remote))
        else:
            if not args.expected:
                parser.error("交付和回读必须提供 --expected REPO BRANCH SHA")
            action = next(k for k in ("push", "merge", "verify") if getattr(args, k) is not None)
            root = Path(getattr(args, action)).resolve()
            print(deliver(root, args.remote, action, *args.expected))
            if action == "verify":
                show_progress(root)
        return 0
    except Stop as exc:
        print(exc, file=sys.stderr)
    except (ValueError, OSError, subprocess.SubprocessError):
        print("未能确认本机授权或 Git 操作，请核对配置及远端状态", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
