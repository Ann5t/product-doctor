"""Product Doctor 的 GitHub 发版授权与已验证文件交付。只从受信任的安装目录运行。"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import quote
import uuid

if __package__:
    from . import verified_push as vcs
else:
    import verified_push as vcs

Stop = vcs.Stop
ROOT = Path(__file__).resolve().parents[1]
SUMS = "SHA256SUMS.txt"
CHANNELS = {"preview": "预览版", "stable": "正式版"}


def policy_file():
    return vcs.user_file("verified-release.json")


def policy(repos, channel):
    if channel not in CHANNELS:
        raise Stop("未指定有效发布通道")
    return dict(scope="verified-release", checkout=str(ROOT), branch="main",
                repositories=vcs.repositories(repos), channel=channel)


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise Stop("发版授权包含重复字段")
    return dict(pairs)


def read_policy():
    path = policy_file()
    if not path.exists():
        return None
    cfg = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(cfg, dict) or cfg != policy(cfg.get("repositories"), cfg.get("channel")):
        raise Stop("发版授权与安装目录或范围不符")
    return cfg


def configure(enable=None, channel=None, disable=False):
    path = policy_file()
    if disable:
        if path.exists():
            try:
                read_policy()
            except (Stop, ValueError, TypeError):
                path.rename(path.with_suffix(".disabled-" + uuid.uuid4().hex))
            else:
                path.unlink()
        return "GitHub 自动发版已关闭"
    cfg = read_policy()
    if enable:
        wanted = policy("all" if enable == ["all"] else enable, channel or "preview")
        if cfg and cfg != wanted:
            raise Stop("范围或通道有变化，需先撤销原授权")
        if not cfg:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as out:
                json.dump(wanted, out, ensure_ascii=False, indent=2)
                out.write("\n")
            cfg = read_policy()
    if cfg:
        scope = cfg["repositories"]
        names = "全部受托的 GitHub 项目" if scope == "all" else ", ".join(scope)
        return f"GitHub 自动发版已开启，{names}，仅{CHANNELS[cfg['channel']]}"


def authorized(root, remote):
    cfg = read_policy()
    if not cfg:
        raise Stop("未开启 GitHub 自动发版")
    repo = vcs.repository_name(root, remote)
    if cfg["repositories"] != "all" and repo not in cfg["repositories"]:
        raise Stop("该仓库未获发版授权")
    return repo, cfg["channel"]


def gh(*args, payload=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GH_HOST="github.com", GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
    data = None
    if payload is not None:
        args = (*args, "--input", "-")
        data = json.dumps(payload, ensure_ascii=False).encode()
    result = subprocess.run(["gh", *args], cwd=ROOT, env=env, input=data,
                            capture_output=True, timeout=900)
    if result.returncode:
        raise Stop("GitHub 操作未确认，请回读草稿、标签和附件再处理，勿覆盖已有版本")
    return result.stdout


def api(repo, endpoint="", method="GET", payload=None):
    return json.loads(gh("api", "--hostname", "github.com", "--method", method,
                         f"repos/{repo}{endpoint}", payload=payload))


def upload(repo, rid, path):
    # Never resolve the tag a second time to find an upload destination.
    endpoint = f"https://uploads.github.com/repos/{repo}/releases/{rid}/assets?name={quote(path.name)}"
    kind = {".apk": "application/vnd.android.package-archive", ".zip": "application/zip",
            ".txt": "text/plain", ".gz": "application/gzip"}.get(path.suffix, "application/octet-stream")
    gh("api", "--hostname", "github.com", "--method", "POST", endpoint, "--input", str(path),
       "-H", f"Content-Type: {kind}", "-H", f"Content-Length: {path.stat().st_size}", "--silent")


def local_check(root, remote, repo, sha, channel):
    if authorized(root, remote) != (repo, channel):
        raise Stop("授权、通道或目标仓库已变化")
    if (vcs.git(root, "rev-parse", "HEAD") != sha
            or vcs.git(root, "status", "--porcelain", "--untracked-files=normal")):
        raise Stop("当前工作树与已验证的提交不一致")


def check_main(repo, sha):
    info = api(repo)
    if (info["full_name"].lower() != repo or info["default_branch"] != "main"
            or info.get("archived") or info.get("disabled")
            or api(repo, "/git/ref/heads/main")["object"]["sha"] != sha):
        raise Stop("GitHub 仓库或 main 已变化，重新核对并验证")


def safe_file(path):
    if not path.is_file() or path.is_symlink() or not path.stat().st_size:
        raise Stop("只接受明确指定的非空普通文件")
    if any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in path.parents):
        raise Stop("文件目录不能使用链接或联接")


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


@contextmanager
def snapshot(root, remote, expected, title, notes, files):
    """Take an immutable-by-convention snapshot outside the working tree before any remote write."""
    repo, sha, tag = expected
    repo = repo.lower()
    _, channel = authorized(root, remote)
    version = r"v?(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
    if channel == "preview":
        version += r"-(?:alpha|beta|preview|rc)(?:\.?[0-9]+)?"
    if not re.fullmatch(version, tag) or not re.fullmatch("[0-9a-f]{40}", sha):
        raise Stop("请使用完整提交号，版本标签须符合已选通道")
    local_check(root, remote, repo, sha, channel)
    safe_file(notes)
    body = notes.read_text(encoding="utf-8-sig").strip()
    if (not body or not title.strip() or "\n" in title or "\r" in title
            or re.search(r"(?i)(?:-----BEGIN [A-Z ]*PRIVATE KEY|gh[pousr]_[\w]{30,}|github_pat_|"
                         r"file:/{2}|[a-z]:[/\\]users[/\\]|thread:/{2})", title + "\n" + body)):
        raise Stop("请检查标题或发布说明是否为空或含私有内容")
    with tempfile.TemporaryDirectory(prefix="pd-release-") as folder:
        directory = Path(folder)
        taken = {SUMS.lower()}
        if not files or len(files) > 99:
            raise Stop("请逐项指定 1 到 99 个已验收的附件")
        for src in files:
            safe_file(src)
            name = src.name
            if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,200}[a-zA-Z0-9]", name)
                    or name.lower() in taken or src.stat().st_size >= 2**31
                    or re.search(r"(?i)(?:^|[._-])(?:jks|pem|key|p12|pfx|p7b|pk8|keystore|"
                                 r"mobileprovision|env|kdbx|log|dmp|unsigned|debug)(?:[._-]|$)", name)):
                raise Stop("附件名称、大小或内容类型不适合自动发布")
            taken.add(name.lower())
            shutil.copyfile(src, directory / name)
        hashes = {p.name: digest(p) for p in sorted(directory.iterdir(), key=lambda p: p.name)}
        sums = directory / SUMS
        sums.write_text("".join(f"{value}  {name}\n" for name, value in hashes.items()),
                        encoding="ascii", newline="\n")
        hashes[SUMS] = digest(sums)
        metadata = dict(tag_name=tag, target_commitish=sha, name=title, body=body,
                        prerelease=channel == "preview")
        plan = json.dumps([repo, metadata, hashes], sort_keys=True, ensure_ascii=False).encode()
        yield directory, metadata, hashes, hashlib.sha256(plan).hexdigest()


def find_release(repo, tag):
    pages = json.loads(gh("api", "--hostname", "github.com", "--paginate", "--slurp",
                          f"repos/{repo}/releases?per_page=100"))
    matches = [r for page in pages for r in page if r["tag_name"] == tag]
    if len(matches) > 1:
        raise Stop("同一标签存在多个版本，请核对草稿")
    return matches[0] if matches else None


def compare(release, metadata, hashes, *, draft, partial=False):
    if release.get("draft") is not draft:
        raise Stop("版本发布状态已改变")
    fields = {k: release[k] for k in metadata}
    fields["body"] = fields["body"].replace("\r\n", "\n").strip()
    if fields != metadata:
        raise Stop("同名版本的目标、通道或说明不一致，不会覆盖")
    actual = {}
    for asset in release["assets"]:
        name = asset["name"]
        if (name in actual or name not in hashes or asset.get("state") != "uploaded"
                or asset.get("digest") != "sha256:" + hashes[name]):
            raise Stop("附件重复、不完整或摘要不符，保留现状")
        actual[name] = asset["digest"]
    if not partial and actual.keys() != hashes.keys():
        raise Stop("缺少已核对的附件")
    return hashes.keys() - actual.keys()


def release(action, root, remote, expected, title, notes, files, reviewed=None, resume=None):
    repo, sha, tag = expected
    repo = repo.lower()
    with snapshot(root, remote, expected, title, notes, files) as (folder, meta, hashes, fingerprint):
        channel = "preview" if meta["prerelease"] else "stable"

        def guard():
            local_check(root, remote, repo, sha, channel)
            check_main(repo, sha)

        def no_tag():
            if vcs.git(root, "ls-remote", "--refs", remote, "refs/tags/" + tag):
                raise Stop("远端标签已存在，不会移动或复用")

        def receipt(item):
            compare(item, meta, hashes, draft=False)
            ref = api(repo, "/git/ref/tags/" + tag)["object"]
            if ref["type"] != "commit" or ref["sha"] != sha:
                raise Stop("远端标签没有指向该提交")
            return f"{item['html_url']} {sha} 已回读 {len(hashes)} 份附件和摘要"

        if action == "plan":
            return json.dumps(dict(repository=repo, **meta, assets=hashes, reviewed=fingerprint),
                              ensure_ascii=False, indent=2)
        if action not in {"verify", "publish"} or (action == "publish" and reviewed != fingerprint):
            raise Stop("未提供本次清单摘要或内容已改变，请重新核对")
        existing = find_release(repo, tag)
        if existing and not existing["draft"]:
            return receipt(existing)
        if action == "verify":
            raise Stop("尚未找到已公开的版本")
        owner = int(gh("api", "--hostname", "github.com", "user", "--jq", ".id"))
        no_tag()
        if existing:
            if existing["id"] != resume:
                raise Stop(f"已有草稿 {existing['id']}，核实是否为本次中断的草稿后再续传")
            item = existing
        else:
            if resume is not None:
                raise Stop("未找到指定草稿，不新建版本")
            guard()
            item = api(repo, "/releases", "POST", dict(meta, draft=True))
        rid = int(item["id"])
        print(f"草稿编号 {rid}", flush=True)
        path = f"/releases/{rid}"

        def inspect_draft(current, partial):
            if current["id"] != rid or current["author"]["id"] != owner:
                raise Stop("草稿编号或发布者与当前任务不一致")
            return compare(current, meta, hashes, draft=True, partial=partial)

        pending = inspect_draft(item, True)
        for name in sorted(pending):
            file = folder / name
            if digest(file) != hashes[name]:
                raise Stop("本机暂存文件发生变化")
            guard()
            no_tag()
            if name not in inspect_draft(api(repo, path), True):
                raise Stop("草稿附件已变化，请核对后续传")
            local_check(root, remote, repo, sha, channel)
            upload(repo, rid, file)
        guard()
        no_tag()
        inspect_draft(api(repo, path), False)
        local_check(root, remote, repo, sha, channel)
        api(repo, path, "PATCH", {"draft": False, "make_latest": "false" if meta["prerelease"] else "true"})
        return receipt(api(repo, path))


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--enable", nargs="+", metavar="REPO")
    mode.add_argument("--disable", action="store_true")
    for action in ("check", "plan", "publish", "verify"):
        mode.add_argument("--" + action, metavar="ROOT", type=Path)
    parser.add_argument("--channel", choices=CHANNELS)
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--expected", nargs=3, metavar=("REPO", "SHA", "TAG"))
    parser.add_argument("--title")
    parser.add_argument("--notes", type=Path)
    parser.add_argument("--asset", action="append", type=Path)
    parser.add_argument("--reviewed", help="本次 --plan 输出的清单摘要")
    parser.add_argument("--resume", type=int, help="只续传本次中断的草稿编号")
    args = parser.parse_args()
    try:
        if args.channel and not args.enable:
            parser.error("只在开启时指定授权通道")
        if (args.reviewed or args.resume is not None) and not args.publish:
            parser.error("只在发布时指定清单摘要或草稿编号")
        if args.status or args.enable or args.disable:
            msg = configure(args.enable, args.channel, args.disable)
            print(msg or "GitHub 自动发版未开启")
            return 0 if msg else 1
        if args.check:
            print(*authorized(args.check.resolve(), args.remote))
        else:
            action = next(k for k in ("plan", "publish", "verify") if getattr(args, k))
            if not (args.expected and args.title and args.notes and args.asset):
                parser.error("请指定 --expected REPO SHA TAG、--title、--notes 和 --asset")
            print(release(action, getattr(args, action).resolve(), args.remote, args.expected,
                          args.title, args.notes, args.asset, args.reviewed, args.resume))
            if action == "verify":
                vcs.show_progress(args.verify.resolve())
        return 0
    except Stop as exc:
        print(exc, file=sys.stderr)
    except (ValueError, OSError, TypeError, KeyError, subprocess.SubprocessError):
        print("未能确认授权或发版状态，请核对配置与 GitHub 回执后再继续", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
