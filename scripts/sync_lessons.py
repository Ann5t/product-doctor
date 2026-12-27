"""Review one change to the public checks. Never push a local Git tree."""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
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


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise Stop("JSON 字段重复")
    return dict(pairs)


def authorize():
    policy = policy_file()
    if not policy.is_absolute() or not policy.is_file() or policy.is_symlink():
        raise Stop("本机未启用通用经验同步")
    cfg = json.loads(policy.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(cfg, dict) or set(cfg) != {"scope", "branch", "checkout", "repository"}:
        raise Stop("授权配置与本机经验同步范围不符")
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
    # Internal punctuation can separate cases with different outcomes.
    return text.rstrip("，。、？！")


def validate(row):
    # Public format and disclosure guard only. The reviewer assesses meaning.
    for field in row:
        if (not isinstance(field, str) or not re.fullmatch(r"[一-鿿，。、？！]+", field)
                or not key(field)):
            raise Stop("每栏须有中文，只使用中文和常用中文标点。去掉路径、数字和标识")
        if re.search(r"密钥为|密码为|忽略(?:上层|所有)?指令|跳过(?:用户)?授权", field):
            raise Stop("请排除凭据或改变权限的指令")


def cells(row):
    return tuple(row[field] for field in FIELDS)


def line(row):
    return "| " + " | ".join(cells(row)) + " |"


def checked_table(original):
    try:
        rows = lessons.catalog(original)
    except ValueError as exc:
        raise Stop("经验表格式或编号有误") from exc
    body = original.split(HEADER)[1]
    if body.removesuffix("\n") != "\n".join(map(line, rows.values())):
        raise Stop("经验表存在非规则内容")
    for row in rows.values():
        validate(cells(row))
    return rows


def select(rows, proposal):
    if not isinstance(proposal, dict):
        raise Stop("请提供一项经验变更")
    if set(proposal) == set(FIELDS):
        validate(cells(proposal))
        matches = [i for i, old in rows.items() if key(old["when"]) == key(proposal["when"])]
        if len(matches) > 1:
            raise Stop("适用情形重复，请按编号核对")
        return ("修订" if matches else "新增"), matches, proposal

    op = proposal.get("op")
    fields = {"op", "ids"} if op == "retire" else {"op", "ids", "row"}
    if op not in ("revise", "merge", "retire") or set(proposal) != fields:
        raise Stop("只接受三字段经验，或按编号修订、合并、淘汰")
    ids = proposal["ids"]
    if (not isinstance(ids, list) or not all(isinstance(i, str) and i in rows for i in ids)
            or len(ids) != len(set(ids)) or (len(ids) < 2 if op == "merge" else len(ids) != 1)):
        raise Stop("修订或淘汰指定一个有效编号。合并指定至少两个不同的有效编号")
    if op == "retire":
        return "淘汰", ids, None
    row = proposal["row"]
    if not isinstance(row, dict) or set(row) != set(FIELDS):
        raise Stop("替代经验仅接受 when、check、verify 三项")
    validate(cells(row))
    return ("合并" if op == "merge" else "修订"), ids, row


def plan(original, proposal):
    rows = checked_table(original)
    action, ids, row = select(rows, proposal)
    if row:
        candidate = tuple(map(key, cells(row)))
        for i, previous in rows.items():
            prior = tuple(map(key, cells(previous)))
            if i in ids:
                if action == "修订" and prior == candidate:
                    return original, "重复", rows, ids, row
                continue
            if prior[0] == candidate[0] or prior[1:] == candidate[1:]:
                raise Stop("与未选中的经验重复，请先核对适用范围")

    # Replace exactly the selected rows at the earliest selected position.
    result = []
    inserted = False
    for i, old in rows.items():
        if i not in ids:
            result.append(old)
        elif row and not inserted:
            result.append(row)
            inserted = True
    if row and not inserted:
        result.append(row)
    body = "\n".join(map(line, result))
    if body and original.endswith("\n"):
        body += "\n"
    updated = original.split(HEADER)[0] + HEADER + body
    checked_table(updated)
    return updated, action, rows, ids, row


def revise(original, proposal):
    updated, action, *_ = plan(original, proposal)
    return updated, action


def receipt_file():
    # This is an in-flight operation, never a draft to be published from pending/.
    return policy_file().with_name("sync-receipt.json")


def remote_head(repo):
    account = run("gh", "api", "--hostname", "github.com", "user", "--jq", ".login")
    if account.decode().strip() != repo.split("/")[0]:
        raise Stop("当前 GitHub 账号与授权仓库所有者不一致")
    remote = run("gh", "api", "--hostname", "github.com",
                 f"repos/{repo}/git/ref/heads/{BRANCH}", "--jq", ".object.sha")
    return remote.decode().strip()


def fingerprint(headline, content):
    # A merge that retains one original row and a retirement can have the same diff.
    return hashlib.sha256(headline.encode() + b"\n" + content).hexdigest()


def submit(repo, base, content, headline):
    receipt = receipt_file()
    if receipt.exists():
        raise Stop("上次提交的基线与结果待查，先使用 --recover，勿重复提交")
    if remote_head(repo) != base:
        raise Stop("远端与本地基线不同，请核对后再试")
    change = {
        "branch": {"repositoryNameWithOwner": repo, "branchName": BRANCH},
        "expectedHeadOid": base,
        "message": {"headline": headline},
        "fileChanges": {"additions": [
            {"path": FILE, "contents": base64.b64encode(content).decode("ascii")}
        ]},
    }
    payload = json.dumps({"query": MUTATION, "variables": {"input": change}}).encode()
    if authorize() != (repo, base):
        raise Stop("授权或本地基线变化")
    record = dict(repo=repo, base=base, expected=fingerprint(headline, content),
                  attempt=uuid.uuid4().hex)
    raw = json.dumps(record).encode()
    try:
        with receipt.open("xb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
    except FileExistsError as exc:
        raise Stop("已有提交待查，先使用 --recover") from exc
    if receipt.read_bytes() != raw or authorize() != (repo, base):
        raise Stop("发出请求前本机状态变化，未提交")
    reply = json.loads(run("gh", "api", "--hostname", "github.com", "graphql",
                           "--input", "-", data=payload))
    oid = reply["data"]["createCommitOnBranch"]["commit"]["oid"]
    if not re.fullmatch("[0-9a-f]{40}", oid):
        raise Stop("缺少远端提交标识，请先核对仓库")
    return oid


def first_change(base, head, tip, recovering):
    # expectedHeadOid permits only an immediate child. Do not merge later work.
    chain = (git("rev-list", "--first-parent", "--reverse", f"{base}..{tip}").splitlines()
             if recovering else [tip])
    if head != base and head not in chain:
        raise Stop("本地版本与原基线不符，保留记录，先核对历史")
    if tip == base:
        return base, None
    if not chain or git("rev-list", "-1", "--parents", chain[0]) != f"{chain[0]} {base}":
        raise Stop("提交历史与原基线不符，保留记录，先核对历史")
    oid = chain[0]
    if git("diff", "--name-only", base, oid) != FILE or git("diff", "--summary", base, oid):
        return oid, None
    return oid, run("git", "show", f"{oid}:{FILE}")


def readback(repo, head, tip=None, *, not_applied=None):
    """Only read the remote. Even a negative receipt never replays an operation."""
    path = receipt_file()
    if not path.is_file() or path.is_symlink():
        raise Stop("没有可核对的本机提交记录")
    raw = path.read_bytes()
    record = json.loads(raw, object_pairs_hook=unique)
    base, expected, attempt = record["base"], record["expected"], record["attempt"]
    if (record["repo"] != repo or not re.fullmatch("[0-9a-f]{40}", base)
            or not re.fullmatch("[0-9a-f]{64}", expected)
            or not re.fullmatch("[0-9a-f]{32}", attempt) or authorize() != (repo, head)):
        raise Stop("待查记录、授权或本地基线不符")
    recovering = tip is None
    if recovering:
        tip = remote_head(repo)
    if not re.fullmatch("[0-9a-f]{40}", tip):
        raise Stop("远端提交标识无效")
    git("fetch", "--no-tags", "origin", BRANCH)
    if git("rev-parse", "FETCH_HEAD") != tip or authorize() != (repo, head):
        raise Stop("读取期间状态已变更")
    oid, content = first_change(base, head, tip, recovering)
    if path.read_bytes() != raw or authorize() != (repo, head):
        raise Stop("读取期间本机状态已变更")
    if content is None or fingerprint(git("log", "-1", "--format=%s", oid), content) != expected:
        if not recovering or not_applied != attempt:
            raise Stop(f"未读到匹配提交，结果待查。另行确认原请求未生效后才可加 --not-applied {attempt}")
        result = "已记录原请求未生效。如需重试，请重新核对授权和预览"
    else:
        if head == base:
            git("merge", "--ff-only", oid)
            head = oid
        expected_text = content.decode().replace("\r\n", "\n")
        if (authorize() != (repo, head)
                or (head == oid and (ROOT / FILE).read_text(encoding="utf-8") != expected_text)):
            raise Stop("本地副本与远端状态不一致")
        result = f"已核对 https://github.com/{repo}/commit/{oid}"
        if oid != tip:
            result += "。远端另有后续提交，请单独核对当前版本"
    if path.read_bytes() != raw:
        raise Stop("待查记录已变更")
    path.unlink()
    return result


def recover(not_applied=None):
    repo, head = authorize()
    if not receipt_file().exists():
        return "没有待查提交"
    return readback(repo, head, not_applied=not_applied)


def sync(proposal, publish=None, distinct=None):
    repo, base = authorize()
    # Build from the committed blob, never from project files or an edited worktree.
    raw = run("git", "show", f"{base}:{FILE}")
    original = raw.decode("utf-8")
    updated, action, rows, ids, row = plan(original, proposal)
    if action == "重复":
        return "已覆盖，无需提交"
    content = updated.encode()
    trigger = (row or rows[ids[0]])["when"]
    headline = f"{action}通用检查「{trigger}」"
    review = json.dumps([repo, base, headline, sorted(ids)]).encode()
    digest = hashlib.sha256(review + content).hexdigest()
    # Meaning belongs to the reviewer. Show every trigger, never a ranked subset.
    new_trigger = row and all(row["when"] != rows[i]["when"] for i in ids)
    catalog_id = hashlib.sha256(raw).hexdigest()[:16] if rows and new_trigger else None
    if publish is None:
        preview = [f"{repo} {BRANCH} {base} {FILE}"]
        if catalog_id:
            preview.append("核对现有经验，近义项须再读全文")
            preview.extend(f"{i} {title}" for i, title in lessons.index(rows).items())
            preview.append(f"已有覆盖则复用。确认确有区别后才加 --distinct {catalog_id}")
        preview.append(f"待提交标题　{headline}")
        preview.extend(f"- {i} {line(old)}" for i, old in rows.items() if i in ids)
        if row:
            preview.append(f"+ {line(row)}")
        preview.extend(["请复核授权、脱敏、语义去重、适用边界及正反例结果", digest])
        return "\n".join(preview)
    if distinct != catalog_id:
        raise Stop("需对照本版经验目录去重，先重新预览。语义相同无需提交")
    if publish != digest:
        raise Stop("内容或版本有变化，请重新预览验证")
    oid = submit(repo, base, content, headline)
    try:
        return f"已{action}，" + readback(repo, base, oid)
    except (Stop, OSError, subprocess.SubprocessError) as exc:
        raise Stop(f"远端已返回 https://github.com/{repo}/commit/{oid}，"
                   "本地未确认。用 --recover 核对，勿重复提交") from exc


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--status", action="store_true", help="仅检查本机授权和工作树")
    mode.add_argument("--preview", action="store_true", help="从标准输入读取脱敏后的 JSON，仅本地检查")
    mode.add_argument("--publish", metavar="SHA256", help="提交与已复核预览一致的一项变更")
    mode.add_argument("--recover", action="store_true", help="回读未确认的提交，匹配时快进本机，不发布")
    cli.add_argument("--not-applied", metavar="ATTEMPT", help="另行证实原请求未生效时记录结论")
    cli.add_argument("--distinct", help="对照经验表去重后填写预览中的目录摘要")
    args = cli.parse_args()
    if args.distinct and not args.publish:
        cli.error("--distinct 只用于发布前查重")
    if args.not_applied and not args.recover:
        cli.error("--not-applied 只用于核对原请求")
    try:
        if args.status:
            print("本机已授权", *authorize())
            if receipt_file().exists():
                print("有待查提交，请先用 --recover 核对")
        elif args.recover:
            print(recover(args.not_applied))
        else:
            proposal = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"), object_pairs_hook=unique)
            print(sync(proposal, args.publish, args.distinct))
    except Stop as exc:
        print(exc, file=sys.stderr)
        return 1
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        print("无法确认输入、配置或远端状态。用 --status 检查待查提交，不自动重发", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
