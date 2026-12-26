"""Find a few relevant checks offline. Advice only, never authority to act."""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

TABLE = Path(__file__).resolve().parents[1] / "references/lessons.md"
HEADER = "| 适用情形 | 下次先查 | 如何复验 |\n| --- | --- | --- |\n"
# Vocabulary, not row numbers. New rules are searchable without editing this file.
ALIASES = {
    "替换": "更换|换掉|改换|换成|改用",
    "已有": "现有|原有|旧版",
    "首用": "首次使用|第一次使用|初次使用",
    "入口": "进入方式|操作途径|完成方式|打开方式",
    "同一": "同一个|一样的|相同的",
    "受阻": "无法完成|不能完成|无法使用|不能用",
    "预览版": "预发布版|测试版本|preview",
    "正式版": "稳定版|stable",
    "跨设备": "多台设备|多设备|跨端|跨平台|手机和电脑|电脑和手机",
    "缓存": "缓存数据|上次结果",
    "同步": "保持一致|双向更新",
    "失效": "不起作用|不生效|读不到|失灵",
    "配置": "设置|设定",
    "流程": "工作流程|操作步骤",
    "重复": "多次|反复",
    "恢复": "找回|还原",
    "等待": "卡住|等待时间",
    "连续操作连按": "连续点击|快速点击|双击|连点",
    "候选": "备选|入选",
    "空结果": "结果为空|返回空白|返回为空|结果是空的",
}


def normalize(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    for key, pattern in ALIASES.items():
        value = re.sub(pattern, key, value)
    return "".join(c for c in value if c.isalnum())


def grams(value):
    return {value[i : i + 2] for i in range(len(value) - 1)}


def matches(query, *, text=None, limit=2):
    raw = TABLE.read_text(encoding="utf-8") if text is None else text
    if raw.count(HEADER) != 1:
        raise ValueError("经验表格式不符")
    query = normalize(query)
    search = grams(query)
    rows, counts = [], Counter()
    for line in raw.split(HEADER)[1].splitlines():
        when, check, verify = line.removeprefix("| ").removesuffix(" |").split(" | ")
        trigger = normalize(when.removesuffix("时"))
        title = grams(trigger)
        detail = grams(normalize(check + verify))
        counts.update(title | detail)
        rows.append((when, check, verify, trigger, title, detail))
    ranked = []
    for when, check, verify, trigger, title, detail in rows:
        common = search & title
        hints = (search & detail) - common
        # A long table full of common verbs must not turn every task into a checklist.
        score = sum(1 / counts[g] ** 0.5 for g in common)
        score += 0.35 * sum(1 / counts[g] ** 0.5 for g in hints)
        if trigger and trigger in query:
            score += 10
        elif score < 1.5 or (len(common) < 2 and len(hints) < 4):
            continue
        key = hashlib.sha256(when.encode()).hexdigest()[:10]
        ranked.append((score, dict(id=key, when=when, check=check, verify=verify)))
    return [row for _, row in sorted(ranked, key=lambda pair: -pair[0])[:limit]]


def main():
    parser = argparse.ArgumentParser(description="按任务查本机经验，不读写项目")
    parser.add_argument("task", help="简短的任务和可能出错的情形")
    args = parser.parse_args()
    try:
        print(json.dumps(matches(args.task), ensure_ascii=False))
    except (ValueError, OSError):
        print("经验表不可用，核对安装后查看 references/lessons.md", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
