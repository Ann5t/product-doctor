"""Trace original instructions to observations without retaining their text."""

import hashlib
import re
import unicodedata

if __package__:
    from .verified_push import Stop
else:
    from verified_push import Stop


# Boundaries are cues for review, not a language model or a classifier of intent.
_BOUNDARY = re.compile(
    r"[\r\n。？！；，、;!?]+|(?<!\d),(?!\d)|(?<!\d)\.(?=\s|$)|"
    r"\b(?:and|then|also)\b|并且|同时|以及|(?<!合)并(?!行|发|列|不|非|无|未|存|联|入|集)",
    re.IGNORECASE,
)


def parts(text):
    if not isinstance(text, str):
        raise Stop("请从原始委托提供 request 或 --request 文件，不能用待办清单代替")
    text = unicodedata.normalize("NFC", text.lstrip("\ufeff"))
    chunks = [" ".join(s.split()) for s in _BOUNDARY.split(text)]
    chunks = [s for s in chunks if s]
    if not chunks:
        raise Stop("没有可核对的原始要求")
    return chunks


def capture(event, initial):
    """Only the input boundary can create the ledger's source fingerprints."""
    if not isinstance(event, dict) or "anchors" in event:
        raise Stop("不能直接提交原文摘要，请提供原始要求")
    op = event.get("op")
    if (
        initial
        or op in ("finish", "withdraw")
        or (op == "add" and event.get("origin") == "request")
    ):
        event = dict(event)
        chunks = parts(event.pop("request", None))
        event["anchors"] = [hashlib.sha256(s.encode("utf8")).hexdigest() for s in chunks]
    return event


def match(previous, current):
    """A fresh reading can restore earlier omissions, never drop a recorded clause."""
    remaining = iter(current)
    for number, anchor in enumerate(previous, 1):
        if anchor not in remaining:
            raise Stop(f"原要求第 {number} 段缺失、改写或换序。请重读原件，保留后续补充和撤回")


def verify(items, anchors, audit):
    """Every clause and every agreed item needs an independently observed outcome."""
    if not anchors or not isinstance(audit, list):
        raise Stop("请对照原文逐段提交 audit。用 --scan 只看原要求")
    covered, checked, observations = set(), set(), set()
    for entry in audit:
        if not isinstance(entry, dict) or entry.keys() - {
            "part",
            "id",
            "status",
            "build",
            "seen",
            "shared",
        }:
            raise Stop("audit 每条需有 part、id、status、seen，已验版本另附 build")
        number, key = entry.get("part"), entry.get("id")
        if type(number) is not int or not 1 <= number <= len(anchors):
            raise Stop("part 须对应 --scan 给出的原文段号")
        row = items.get(key) if isinstance(key, str) else None
        if not row or row["kind"] == "idea":
            raise Stop(f"原文第 {number} 段尚无对应承诺。漏项先用 add 补回")
        if "shared" in entry and not isinstance(entry["shared"], str):
            raise Stop("shared 需要文字说明")
        if key in checked:
            reason = entry.get("shared")
            if not isinstance(reason, str) or not reason.strip() or reason == entry.get("seen"):
                raise Stop(
                    f"{key} 已用于另一段。独立交付请用 add 补回，同一结果请用 shared 说明对应关系"
                )
        status = row.get("state")
        if status not in ("pass", "block", "withdraw"):
            status = "waiting"
        if entry.get("status") != status:
            raise Stop(f"{key} 的复核结论与实际进度不符。请先核实结果或重开失效项")
        expected = row.get("build") if status == "pass" else None
        if entry.get("build") != expected:
            raise Stop(f"{key} 的实际验收版本与复核不符。请检查交付入口和 build")
        seen = entry.get("seen")
        value = (
            re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", seen).casefold())
            if isinstance(seen, str)
            else ""
        )
        if (
            not value
            or value in observations
            or value in {"通过", "已完成", "已验证", "已检查", "ok", "pass"}
        ):
            raise Stop(f"原文第 {number} 段需有独立的实际观察，不能复用同一句结论")
        observations.add(value)
        covered.add(number)
        checked.add(key)
    missing = set(range(1, len(anchors) + 1)) - covered
    if missing:
        raise Stop(f"原文第 {min(missing)} 段没有验收依据。用 --scan 复查，漏项先用 add 补回")
    absent = {k for k, row in items.items() if row["kind"] != "idea"} - checked
    if absent:
        raise Stop("以下承诺未与原要求和结果核对：" + "、".join(sorted(absent)))
