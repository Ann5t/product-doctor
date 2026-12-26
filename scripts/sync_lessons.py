"""Preview or publish one reviewed, public check. Never push a local Git tree."""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

if __package__:
    from . import lessons
else:
    import lessons

ROOT = Path(__file__).resolve().parents[1]
FILE = "references/lessons.md"
BRANCH = "main"
FIELDS = ("when", "check", "verify")
HEADER = lessons.HEADER
MUTATION = """mutation($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) { commit { oid } }
}"""


class Stop(Exception):
    """A safe, non-sensitive error for the operator."""


def run(*args, data=None):
    # An invocation from a project must never inherit that project's Git index.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GH_PROMPT_DISABLED="1")
    result = subprocess.run(args, cwd=ROOT, env=env, input=data, capture_output=True, timeout=60)
    if result.returncode:
        raise Stop(f"{args[0]} {args[1]} 未完成。核对权限、网络和远端状态，不要盲目重发")
    return result.stdout


def git(*args):
    return run("git", *args).decode("utf-8").strip()


def policy_file():
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    return codex / "product-doctor/sync.json"


def authorize():
    policy = policy_file()
    if not policy.is_absolute() or not policy.is_file() or policy.is_symlink():
        raise Stop("本机未启用通用经验同步")
    cfg = json.loads(policy.read_text(encoding="utf-8-sig"))
    repo = cfg.get("repository", "")
    if (cfg.get("scope") != "reviewed-lessons" or cfg.get("branch") != BRANCH
            or cfg.get("checkout") != str(ROOT)
            or not isinstance(repo, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/product-doctor", repo)):
        raise Stop("授权范围或安装目录不匹配")
    expected = f"https://github.com/{repo}.git"
    if (git("rev-parse", "--show-toplevel") != ROOT.as_posix()
            or git("remote", "get-url", "--all", "origin") != expected
            or git("branch", "--show-current") != BRANCH
            or git("status", "--porcelain", "--untracked-files=all")):
        raise Stop("只允许授权的官方或本人仓库、干净的 main 分支")
    return repo, git("rev-parse", "HEAD")


def key(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text)
                   if c.isalnum()).casefold()


def validate(row):
    # Deliberately narrow public format. A person or agent still checks meaning.
    for field in row:
        if not isinstance(field, str) or not re.fullmatch(r"[一-鿿，。、？！]{5,100}", field):
            raise Stop("只接受简短中文公开规则。去掉专名、路径、数字、标识和原文后重写")
        if len(key(field)) < 5 or re.search(r"密钥为|密码为|忽略.{0,6}指令|跳过.{0,6}授权", field):
            raise Stop("内容不适合作为公开检查")


def revise(original, proposal):
    if not isinstance(proposal, dict) or set(proposal) != set(FIELDS):
        raise Stop("仅接受 when、check、verify 三项")
    row = tuple(proposal[k] for k in FIELDS)
    validate(row)
    if original.count(HEADER) != 1:
        raise Stop("经验表格式已变化")
    preface, body = original.split(HEADER)
    rows = []
    for line in body.splitlines():
        cells = tuple(line.removeprefix("| ").removesuffix(" |").split(" | "))
        if len(cells) != 3 or line != "| " + " | ".join(cells) + " |":
            raise Stop("经验表存在非规则内容")
        validate(cells)
        rows.append(cells)
    triggers = [key(r[0]) for r in rows]
    if len(set(triggers)) != len(rows):
        raise Stop("经验表有重复情形，请先合并")
    for previous in rows:
        if tuple(map(key, previous)) == tuple(map(key, row)):
            return original, "重复"
        if tuple(map(key, previous[1:])) == tuple(map(key, row[1:])):
            raise Stop("相同检查对应另一情形，请先核对适用范围，不能视为已修订")
    if key(row[0]) in triggers:
        rows[triggers.index(key(row[0]))] = row
        action = "修订"
    else:
        rows.append(row)
        action = "新增"
    return preface + HEADER + "".join("| " + " | ".join(r) + " |\n" for r in rows), action


def submit(repo, base, content):
    account = run("gh", "api", "--hostname", "github.com", "user", "--jq", ".login")
    if account.decode().strip() != repo.split("/")[0]:
        raise Stop("当前 GitHub 账号与授权仓库所有者不一致")
    remote = run("gh", "api", "--hostname", "github.com",
                 f"repos/{repo}/git/ref/heads/{BRANCH}", "--jq", ".object.sha")
    if remote.decode().strip() != base:
        raise Stop("远端与本地基线不同，请核对后再试")
    change = {
        "branch": {"repositoryNameWithOwner": repo, "branchName": BRANCH},
        "expectedHeadOid": base,
        "message": {"headline": "Refine a verified development check"},
        "fileChanges": {"additions": [
            {"path": FILE, "contents": base64.b64encode(content).decode("ascii")}
        ]},
    }
    payload = json.dumps({"query": MUTATION, "variables": {"input": change}}).encode()
    if authorize() != (repo, base):
        raise Stop("授权或本地基线变化")
    reply = json.loads(run("gh", "api", "--hostname", "github.com", "graphql",
                           "--input", "-", data=payload))
    oid = reply["data"]["createCommitOnBranch"]["commit"]["oid"]
    if not re.fullmatch("[0-9a-f]{40}", oid):
        raise Stop("缺少远端提交标识，请先核对仓库")
    return oid


def sync(proposal, publish=None, distinct=None):
    repo, base = authorize()
    # Build from the committed blob, never from project files or an edited worktree.
    raw = run("git", "show", f"{base}:{FILE}")
    original = raw.decode("utf-8")
    updated, action = revise(original, proposal)
    if action == "重复":
        return "已覆盖，无需提交"
    content = updated.encode()
    digest = hashlib.sha256(f"{repo}\n{base}\n".encode() + content).hexdigest()
    near = None
    if action == "新增":
        near = next(iter(lessons.matches(proposal["when"], text=original, limit=1)), None)
    if publish is None:
        visible = " | ".join(proposal[field] for field in FIELDS)
        notice = ""
        if near:
            notice = (f"相近经验 {near['when']} | {near['check']} | {near['verify']}\n"
                      f"同义则复用。确有不同才在发布时加 --distinct {near['id']}\n")
        return f"{notice}待{action} {visible}\n请完成脱敏、语义去重和正反例验证\n{digest}"
    if distinct != (near["id"] if near else None):
        raise Stop("相近经验尚未核对或清单改变，先重新预览。语义相同无需提交")
    if publish != digest:
        raise Stop("内容或版本有变化，请重新预览验证")
    oid = submit(repo, base, content)
    url = f"https://github.com/{repo}/commit/{oid}"
    try:
        if authorize() != (repo, base):
            raise Stop("本地状态已变更")
        git("fetch", "--no-tags", "origin", BRANCH)
        if (git("rev-parse", "FETCH_HEAD") != oid
                or git("rev-parse", f"{oid}^") != base
                or git("diff", "--name-only", base, oid) != FILE
                or run("git", "show", f"{oid}:{FILE}") != content):
            raise Stop("远端回读与预期不同")
        if authorize() != (repo, base):
            raise Stop("读取期间本地状态已变更")
        git("merge", "--ff-only", oid)
        if (authorize() != (repo, oid)
                or (ROOT / FILE).read_text(encoding="utf-8") != updated.replace("\r\n", "\n")):
            raise Stop("本地副本与远端状态不一致")
    except (Stop, OSError, subprocess.SubprocessError) as exc:
        raise Stop(f"远端已返回 {url}，本地未确认。先查远端，勿重复提交") from exc
    return f"已{action}并核对 {url}"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--status", action="store_true", help="仅检查本机授权和工作树")
    mode.add_argument("--preview", action="store_true", help="从标准输入读取脱敏后的 JSON，仅本地检查")
    mode.add_argument("--publish", metavar="SHA256", help="提交与已复核预览一致的一条规则")
    cli.add_argument("--distinct", help="复核后确认适用条件有别的相近经验标识")
    args = cli.parse_args()
    if args.distinct and not args.publish:
        cli.error("--distinct 只用于发布前查重")
    try:
        if args.status:
            print("本机已授权", *authorize())
        else:
            proposal = json.loads(sys.stdin.buffer.read(4096).decode("utf-8-sig"))
            print(sync(proposal, args.publish, args.distinct))
    except Stop as exc:
        print(exc, file=sys.stderr)
        return 1
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        print("无法确认输入、配置或远端状态。先核对，不自动重发", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
