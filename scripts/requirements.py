"""Trace original instructions to observations without retaining their text."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass, replace

if __package__:
    from .verified_push import Stop
else:
    from verified_push import Stop


# New requests use punctuation solely for locating text. A single location can
# belong to any number of explicitly named outcomes, whatever the language.
_BOUNDARY = re.compile(r"[\r\n。？！；，、;!?]+|(?<!\d),(?!\d)|(?<!\d)\.(?=\s|$)")
# Frozen v16 numbering for existing ledgers. Never used to authorize a decision.
_OLD_BOUNDARY = re.compile(
    r"[\r\n。？！；，、;!?]+|(?<!\d),(?!\d)|(?<!\d)\.(?=\s|$)|"
    r"\b(?:and|then|also)\b|并且|同时|以及|(?<!合)并(?!行|发|列|不|非|无|未|存|联|入|集)",
    re.IGNORECASE,
)


_V16 = re.compile(
    _OLD_BOUNDARY.pattern + r"|(?<![参给赋授赠提])与(?!其)|(?<![缓平调饱柔亲温])和(?!平|谐|睦)|"
    r"(?:之?后)(?=\s*(?:再|在|同时|也|将|把|更新|安装|启用|发布|同步|下载|部署|检查|验证))",
    re.IGNORECASE,
)


def digest(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def marks(text):
    """Composable stamps for separators, including punctuation on either side of a message."""
    return "".join(digest(c) for c in text.strip("\n"))


@dataclass(frozen=True)
class Junction:
    """Neither fragment is allowed to overwrite the other's leading or trailing marks."""

    tail: str
    head: str

    def matches(self, actual):
        if actual == self or actual == self.tail + self.head:
            return True
        if not self.tail and not self.head:
            return actual in {marks(v) for v in ("。", ".", "；", ";")}
        return actual == self.tail + digest("\n") + self.head


def dissect(text, *, old=False):
    """Review hints may ignore words. The independent source witness must not."""
    if not isinstance(text, str):
        raise Stop("请从原始委托提供 request 或 --request 文件，不能用待办清单代替")
    text = (
        unicodedata.normalize("NFC", text.lstrip("\ufeff"))
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    chunks, literal = [], []
    end = 0
    start = 0
    for boundary in (_V16 if old else _BOUNDARY).finditer(text + "\n"):
        content = " ".join(text[start : boundary.start()].split())
        if content:
            segment = text[start : boundary.start()]
            position = start + len(segment) - len(segment.lstrip())
            phrase = segment.strip()
            literal.extend((marks(text[end:position]), digest(phrase)))
            end = position + len(phrase)
            chunks.append(content)
        start = boundary.end()
    if not chunks:
        raise Stop("没有可核对的原始要求")
    literal.append(marks(text[end:]))
    return chunks, literal


def parts(text, *, old=False):
    return dissect(text, old=old)[0]


def fingerprints(text, *, old=False):
    return [digest(s) for s in parts(text, old=old)]


def capture(event, initial, *, old=False):
    """Only the input boundary can create the ledger's source fingerprints."""
    if not isinstance(event, dict) or {
        "anchors",
        "prior",
        "schema",
        "joins",
        "literal",
    }.intersection(event):
        raise Stop("不能直接提交原文摘要或记录版本，请提供原始要求")
    op = event.get("op")
    if (
        initial
        or op in ("finish", "withdraw")
        or (op == "reopen" and "request" in event)
        or (op == "add" and event.get("origin") == "request")
        or (op == "add" and event.get("origin") == "gap" and "request" in event)
        or (op == "adopt" and ("bindings" in event or "part" in event))
    ):
        event = dict(event)
        text = event.pop("request", None)
        chunks, literal = dissect(text, old=old)
        event["anchors"] = [digest(s) for s in chunks]
        event["literal"] = literal
        if op == "adopt" and "bindings" in event:
            event["prior"] = [
                digest(" ".join(phrase.split()))
                for phrase in _OLD_BOUNDARY.split(
                    unicodedata.normalize("NFC", text.lstrip("\ufeff"))
                )
                if phrase.strip()
            ]
    return event


def preserve_original(saved, before, after, event):
    """Compare text and the links between occurrences. A change can add, never replace.

    Each fragment has 2n+1 stamps: leading marks, phrase, separator, …, trailing
    marks. Joins keep both original edges. Only old formats have unknown stamps.
    Pre-17 data establishes a seal only once the original is provided again.
    """
    if "literal" not in event:
        return saved
    new = tuple(event["literal"])
    source = tuple(event["anchors"])
    if len(new) != 2 * len(source) + 1:
        raise Stop("原文核对记录不完整")
    if event["op"] == "adopt" and "bindings" in event:
        return new
    if not before:
        return new
    saved = saved or (None,) * (2 * len(before) + 1)
    if source != after:
        if after == before + source:
            # The next message may be supplied separately and later concatenated.
            boundary = Junction(saved[-1] or "", new[0])
            return saved[:-1] + (boundary,) + new[1:]
        if len(source) >= len(after) or after[-len(source) :] != source:
            raise Stop("请按时间提供同一份完整原文")
        # Further decisions for an already registered message.
        start = len(saved) - len(new)
        boundary = saved[start]
        if isinstance(boundary, Junction):
            if boundary.head != new[0]:
                raise Stop("分次提交的变更开头与原件不符，请核对完整原文")
        elif boundary and not boundary.endswith(new[0]):
            raise Stop("该条变更的开头与完整原文不符")
        new = saved[: start + 1] + new[1:]
    positions = match(before, after)

    # Map every original phrase AND every original edge. A missing phrase
    # inserted into an edge lengthens that interval, never deletes its constraint.
    for old, current in positions.items():
        if saved[2 * old - 1] not in (None, new[2 * current - 1]):
            raise Stop(f"原文第 {old} 段的字面内容有改动，请重新核对原件")
    for n in range(len(before) + 1):
        begin = positions.get(n, 0)
        end = positions.get(n + 1, len(after) + 1)
        edges = new[2 * begin : 2 * end : 2]
        if not preserves_edge(saved[2 * n], edges, n == 0, n == len(before)):
            raise Stop(f"原文第 {max(n, 1)} 段相邻文字或标点有改动，请按原件核对。变更应追加新指令")
    return new


def preserves_edge(original, edges, leading, trailing):
    if original is None:
        return True  # Legacy ledger. Inspect the original separately.
    if len(edges) == 1:
        return (
            original.matches(edges[0]) if isinstance(original, Junction) else original == edges[0]
        )
    if isinstance(original, Junction):
        return edges[0].startswith(original.tail) and edges[-1].endswith(original.head)
    if leading:
        return edges[-1].endswith(original)
    if trailing:
        return edges[0].startswith(original)
    return original in edges


def match(previous, current):
    """Return the new positions of original clauses, preserving order and duplicates."""
    remaining = iter(enumerate(current, 1))
    positions = {}
    for number, anchor in enumerate(previous, 1):
        for index, digest in remaining:
            if digest == anchor:
                positions[number] = index
                break
        else:
            raise Stop(f"原要求第 {number} 段缺失、改写或换序。请重读原件，保留后续补充和撤回")
    return positions


def obligations(items):
    return [key for key, row in items.items() if row["kind"] != "idea"]


def active(items):
    """Only a live obligation can carry impact, versions or a delivery."""
    return [key for key in obligations(items) if items[key].get("state") != "withdraw"]


def outputs(items):
    return [key for key in active(items) if items[key].get("output")]


def numbers(value, allowed, field):
    if (
        not isinstance(value, list)
        or not value
        or not all(type(n) is int and n in allowed for n in value)
        or len(value) != len(set(value))
    ):
        raise Stop(f"请给 {field} 提供范围内不重复的原文段号数组")
    return list(value)


def parts_for(value, allowed):
    return numbers([value] if type(value) is int else value, allowed, "part")


def initial(items, anchors, bindings=None):
    """Bind before observing outcomes. Extra clauses stay visible until a gap is filled."""
    keys = obligations(items)
    if bindings is None:
        return {key: [min(i, len(anchors))] for i, key in enumerate(keys, 1)}
    if not isinstance(bindings, dict) or set(bindings) != set(keys):
        raise Stop("bindings 须列出每个承诺的原文段号，不含可选想法")
    allowed = range(1, len(anchors) + 1)
    return {key: numbers(value, allowed, key) for key, value in bindings.items()}


def unbound(state):
    assigned = {n for numbers in state["bindings"].values() for n in numbers}
    return sorted(set(range(1, len(state["anchors"]) + 1)) - assigned)


@dataclass(frozen=True)
class Message:
    """An amendment's context survives every later filing, including its own."""

    parts: tuple
    claims: tuple = ()
    open_actions: frozenset = frozenset()
    interrupted: frozenset = frozenset()
    directed: tuple = ()

    def remap(self, positions):
        return Message(
            tuple(positions[n] for n in self.parts),
            tuple((positions[n], key, role) for n, key, role in self.claims),
            frozenset((positions[n], role) for n, role in self.open_actions),
            self.interrupted,
            tuple((positions[n], owner, op) for n, owner, op in self.directed),
        )

    def available(self, role):
        """A single replacement can both retire an order and introduce another."""
        return {
            n
            for n, action in self.open_actions
            if role == action or (role == "request" and action == "withdraw")
        }


def closes_scope(state, event, interrupted):
    """A replacement must survive the time needed to settle the displaced request."""
    if event["op"] != "try":
        return event["op"] == "finish"
    if any("pending" in state["items"][k] for k in interrupted):
        return False
    return not (event.get("verify") and event["id"] in interrupted)


def settle_messages(messages, state, event):
    if event["op"] not in ("finish", "try"):
        return messages
    return tuple(
        replace(m, open_actions=frozenset())
        if m.open_actions and closes_scope(state, event, m.interrupted)
        else m
        for m in messages
    )


def coherent_claim(direction, owner, role):
    """One named decision constrains that target, never an entire sentence."""
    return not owner or role in (direction, "record")


def expand(book, event):
    """The reader names every target. Apply all decisions in one ledger revision."""
    if "also" not in event:
        yield event
        return
    also = event["also"]
    primary = event.get("id")
    role = event.get("op")
    original = book.agreement
    if (
        role not in ("withdraw", "reopen")
        or not isinstance(also, dict)
        or not also
        or not isinstance(primary, str)
        or not isinstance(event.get("restates", {}), dict)
        or not set(also) <= {p.key for p in original.orders} - {primary}
        or set(also).intersection(event.get("restates", {}))
        or "anchors" not in event
    ):
        raise Stop("also 须明确列出同批撤回或恢复的其他原事项，不能同时重申")
    source = tuple(event["anchors"])
    old = original.source
    offset = len(old)
    length = len(source) - (offset if source[:offset] == old else 0)
    new = range(offset + 1, offset + length + 1)
    selected = {}
    for key, part in ((primary, event.get("part")), *also.items()):
        group = frozenset(parts_for(part, new))
        if any(group != prior and group.intersection(prior) for prior in selected.values()):
            raise Stop("同批决定共用原文时填写相同段号，否则分别列出各自的段号")
        selected[key] = group
    yield event
    for key, part in also.items():
        yield dict(op=role, id=key, part=part, anchors=event["anchors"], evidence=event["evidence"])


def check_claims(message):
    """A distinct replacement is subject to Agreement.distinct and Facts.check_order."""
    for position, owner, role in message.claims:
        for n, key, action in message.directed:
            if n == position and not coherent_claim(action, owner == key, role):
                raise Stop(f"第 {position} 段对 {owner} 已有明确决定，请核对该事项的动作")


def record_messages(messages, before, after, state, event):
    """Typed source history is independent of the command used to enter a clause."""
    directed = ()
    if "also" in event:
        allowed = range(len(before.source) + 1, len(after.source) + 1)
        directed = tuple(
            (n, key, event["op"])
            for key, part in ((event["id"], event["part"]), *event["also"].items())
            for n in parts_for(part, allowed)
        ) + tuple(
            (n, key, "restate")
            for key, part in event.get("restates", {}).items()
            for n in parts_for(part, allowed)
        )
    if before == after or "bindings" not in state:
        return settle_messages(messages, state, event)
    op = event["op"]
    if (op == "adopt" and "part" not in event) or event.get("origin") == "bug":
        return messages
    positions = match(before.source, after.source)
    prior = {positions[i]: owners for i, owners in enumerate(before.owners, 1)}
    if event.get("origin") == "gap" and before.source != after.source:
        messages = tuple(m.remap(positions) for m in messages)
    elif len(after.source) > len(before.source) and (
        op in ("withdraw", "reopen") or event.get("origin") == "request"
    ):
        new = tuple(range(len(before.source) + 1, len(after.source) + 1))
        change = state.get("change", {})
        messages += (
            Message(
                new,
                interrupted=frozenset(change.get("interrupted", ())),
                directed=directed,
            ),
        )
    result = []
    for m in messages:
        additions = tuple(
            (
                n,
                key,
                "restate"
                if key in event.get("restates", {})
                else "record"
                if op == "adopt"
                else op,
            )
            for n in m.parts
            for key in sorted(after.owners[n - 1] - prior.get(n, frozenset()))
        )
        if additions:
            shared = ((n, role) for n, _, role in additions if role in ("withdraw", "reopen"))
            m = replace(m, claims=m.claims + additions, open_actions=m.open_actions.union(shared))
            if "_facts" in state:
                check_claims(m)
        result.append(m)
    return tuple(result)


def pending_message(state, part, role=None):
    book = state.get("_facts")
    if book is None:
        return
    for m in book.messages:
        if part in m.parts and (
            any(not book.agreement.owners[n - 1] for n in m.parts) or part in m.available(role)
        ):
            return m


def attach_history(state, event):
    """Record an earlier superseded clause without treating it as a new decision."""
    key = event["id"]
    links = state.get("bindings", {}).get(key)
    if not links or event["anchors"] != state["anchors"]:
        raise Stop("补记旧指令需要原事项和按时间排列的完整原文")
    parts = parts_for(event["part"], unbound(state))
    if not all(n < max(links) and pending_message(state, n) for n in parts):
        raise Stop("只能补记已被该事项后续指令取代的未分配段落，新增要求需单独登记")
    links[:] = sorted(links + parts)
    batch = state.get("change")
    if batch:
        batch.setdefault("expired", set()).update(parts)


def start_work(state, event):
    """A settled instruction cannot withdraw later work. Leave its unused parts open."""
    batch = state.get("change")
    if not batch:
        return
    if not closes_scope(state, event, batch.get("interrupted", ())):
        return
    # Derive expiry from the chronology even when reading an earlier schema.
    # Old accepted events stay readable. New writes cannot inherit their permission.
    batch.setdefault("expired", set()).update(batch["used"])


def suspend_change(state):
    """Keep unassigned clauses while a receipt takes priority over a scope change."""
    batch = state.get("change")
    if not batch or "_facts" in state:
        return
    if batch.get("shared") or any(n >= batch["first"] for n in unbound(state)):
        batch["reserved"] = list(batch["used"])
    else:
        state.pop("change")


def change(state, e):
    """Assign the new obligation at the time of a scope change, never at finish."""
    key = e["id"]
    links = state["bindings"]
    current = state["anchors"]
    cancel = e["op"] == "withdraw"
    restore = e["op"] == "reopen"
    origin = e["op"] if cancel or restore else e["origin"]
    if origin == "bug":
        if "part" in e or "restates" in e or "also" in e:
            raise Stop("缺陷沿用所属承诺的原文段号")
        links[key] = [links[e["parent"]][0]]
        return
    supplied = e.get("part")
    incoming = e.get("anchors")
    if origin == "gap":
        if "restates" in e:
            raise Stop("补漏使用 part，只有用户变更能重申已有约定")
        if incoming:
            positions = match(current, incoming)
            for target, numbers in links.items():
                links[target] = [positions[n] for n in numbers]
            state["anchors"] = current = incoming
            state.pop("change", None)
        choices = unbound(state)
        if not choices and len(current) == 1:
            choices = [1]
        allowed = range(1, len(current) + 1)
    else:
        if not incoming:
            raise Stop("请提供本次范围变更的原文")
        # A single correction may cancel one item and introduce a replacement.
        previous = state.get("change")
        old_message = None
        if incoming == current and "part" in e:
            selected = parts_for(supplied, range(1, len(current) + 1))
            original = pending_message(state, selected[0], origin)
            if original and (not previous or previous["first"] != original.parts[0]):
                old_message = original
        if old_message:
            # A directive may name several existing targets. Exact references
            # retain that role until work starts, but never authorize a new role.
            share = old_message.available(origin)
            batch = dict(
                first=old_message.parts[0],
                full=True,
                used=[],
                reserved=set(range(1, len(current) + 1))
                - set(old_message.parts).intersection(unbound(state))
                - share,
            )
        elif previous and incoming in (previous["source"], current):
            batch = previous
            if incoming == current:
                batch["full"] = True
        else:
            full = incoming[: len(current)] == current
            delta = incoming[len(current) :] if full else incoming
            if not delta or not (full or any(d not in current for d in delta)):
                raise Stop("未找到新的变更依据，请提供本次补充或撤回的原文")
            first = len(current) + 1
            batch = dict(source=delta, first=first, used=[], full=full)
            state["change"] = batch
            state["anchors"] = current = current + delta
        reserved = set(batch.get("reserved", ()))
        if "part" in e:
            reserved.difference_update(batch.get("shared", ()))
        if not (state.get("_v14") or state.get("_v15")):
            reserved.update(batch.get("expired", ()))
        allowed = [n for n in range(batch["first"], len(current) + 1) if n not in reserved]
        choices = [n for n in allowed if n not in batch["used"]]
        if "_facts" in state:
            if "part" not in e and len(choices) > 1:
                raise Stop("本次有多段原话，请读取后用 part 明确指定对应段号")
        elif not cancel and len(choices) == 2:
            choices.reverse()  # Restore the assignments in an accepted pre-17 event.
    selected = parts_for(supplied if "part" in e else next(iter(choices), None), allowed)
    if origin != "gap":

        def remember(owner, role, values):
            # A repeated fragment needs a fresh occurrence and a recorded relationship.
            # No part of the phrase, including the word before it, selects the action.
            book = state.get("_facts")
            permitted = set()
            if book is not None:
                permitted = {
                    n for n in values if any((n, owner, role) in m.directed for m in book.messages)
                }
                if "also" in e and owner == key:
                    permitted.update(values)
                if batch["full"] or owner != key:
                    known = {
                        book.agreement.source[n - 1]
                        for m in book.messages
                        for n, subject, action in m.claims
                        if (action == role and (owner == key or subject == owner))
                        or (subject == owner and role == "reopen" and action == "restate")
                    }
                    # An unassigned part of a recorded change can cite an existing
                    # target. Require the reader's explicit operation, item and
                    # occurrence in the full source; never derive one from text.
                    related = (
                        "part" in e
                        and incoming == current
                        and any(
                            n in message.parts
                            and any(action == role for _, _, action in message.claims)
                            for message in book.messages
                            for n in values
                        )
                    )
                    if role == "reopen" or related:
                        known.update(book.agreement.source[n - 1] for n in book.order_parts(owner))
                    permitted.update(n for n in values if current[n - 1] in known)
            else:
                # Replay already accepted pre-17 events without inventing new decisions.
                permitted.update(values)
            assign(values, permitted)

        def assign(values, permitted=(), *, new_item=False):
            old = set(current[: batch["first"] - 1])
            words = {current[n - 1] for n in values}
            # A full transcript proves the occurrence is new, not which item it
            # describes. Tie a repeated condition to a new clause in this group.
            fresh_group = (
                new_item
                and batch["full"]
                and (
                    bool(words - old)
                    or ("_facts" in state and state["_facts"].independent_repeat(e, values))
                )
            )
            if not fresh_group and any(
                n not in permitted and current[n - 1] in old for n in values
            ):
                raise Stop(
                    "不能用旧要求充当新的变更依据。独立重复已验收的整项时，附追加后的完整原文、新 part、affects:[] 和 reason"
                )

        # All references in this decision share the same immutable starting point.
        # A position belongs to a set of targets, not to the first one visited.
        restates = e.get("restates", {})
        if not isinstance(restates, dict):
            raise Stop("restates 应是待验事项到本次重申段号的映射")
        claimed_before = frozenset(batch["used"])
        reaffirmed = {target: parts_for(value, allowed) for target, value in restates.items()}
        for target, values in reaffirmed.items():
            if (
                target not in links
                or target == key
                or claimed_before.intersection(values)
                or state["items"][target].get("state") in ("pass", "withdraw")
            ):
                raise Stop("重申只能指向待验事项。请用本次新段号，同批多个事项可以共用")
            remember(target, "reopen", values)
        if cancel or restore:
            remember(key, origin, selected)
        else:
            assign(selected, new_item=True)
        # Commit occupancy once. Number of owners and JSON field order cannot
        # change the positions available to any other member of the same group.
        batch["used"] = sorted(claimed_before.union(selected, *reaffirmed.values()))
        for target, values in reaffirmed.items():
            links[target].extend(values)
        # A single directive can affect several items. Settling an outstanding
        # request must not consume its wording. Only an explicit part can re-use it,
        # and the same item cannot claim that part twice. A new message closes it.
        interrupted = {k for k, row in state["items"].items() if "pending" in row}
        if state.get("attempt"):
            interrupted.add(state["attempt"]["id"])
        if interrupted:
            batch.setdefault("interrupted", set()).update(interrupted)
            batch.setdefault("shared", set()).update(selected)
    if cancel or restore:
        if set(selected).intersection(links[key]):
            raise Stop("这段原文已经用于该项，撤回或恢复需要新的变更依据")
        links[key].extend(selected)
    else:
        links[key] = selected


def verify(items, anchors, audit, bindings=None):
    """Every clause and every agreed item needs an independently observed outcome."""
    if not anchors or not isinstance(audit, list):
        raise Stop("请对照原文逐段提交 audit。用 --scan 只看原要求")
    pairs = {(n, k) for k, ns in (bindings or {}).items() for n in ns}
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
        if bindings is not None:
            if (number, key) not in pairs:
                raise Stop(
                    f"原文第 {number} 段未分配给 {key} 或重复核对。漏项用 add 补回，shared 不能改配"
                )
            pairs.remove((number, key))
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
        # The reader assesses sufficiency. The record checks presence, independent
        # observations and whether the submitted text just repeats the status field.
        if not value or value in observations or value == status:
            raise Stop(f"原文第 {number} 段需有独立的实际观察，不能复用同一句结论")
        observations.add(value)
        covered.add(number)
        checked.add(key)
    missing = set(range(1, len(anchors) + 1)) - covered
    if missing:
        raise Stop(f"原文第 {min(missing)} 段没有验收依据。用 --scan 复查，漏项先用 add 补回")
    if pairs:
        number, key = min(pairs)
        raise Stop(f"缺少原文第 {number} 段对应 {key} 的实际观察")
    absent = set(obligations(items)) - checked
    if absent:
        raise Stop("以下承诺未与原要求和结果核对：" + "、".join(sorted(absent)))
