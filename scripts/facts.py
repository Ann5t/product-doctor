"""Immutable obligations and observations, projected from accepted events, never from a review."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from enum import Enum

if __package__:
    from . import artifacts, operations, requirements
    from .verified_push import Stop
else:
    import artifacts
    import operations
    import requirements
    from verified_push import Stop


@dataclass(frozen=True)
class Promise:
    key: str
    origin: str
    kind: str
    accept: str
    output: str | None
    expected: int | tuple
    after: tuple
    line: str | None
    variants: tuple

    @property
    def target(self):
        """Working IDs and formatting are not evidence of distinct deliverables."""
        name = unicodedata.normalize("NFKC", self.accept).casefold()
        name = " ".join(name.split()).rstrip("。.!? ")
        # Chinese labels often insert a space before an acronym. Keep internal
        # spaces in filenames and identifiers significant.
        return re.sub(
            r"(?<=[\u3400-\u9fff]) (?=[a-z0-9])|(?<=[a-z0-9]) (?=[\u3400-\u9fff])", "", name
        )

    @classmethod
    def from_item(cls, key, row, declared=None):
        expected = row.get("expected_files", 0)
        return cls(
            key,
            row.get("origin", "brief"),
            row.get("kind", "must"),
            row["accept"],
            declared.output if declared else row.get("output"),
            tuple(expected) if isinstance(expected, list) else expected,
            tuple(row.get("after", ())),
            row.get("line"),
            tuple(sorted(row.get("expected_variants", {}).items())),
        )

    def check_files(self, files):
        for name, minimum in self.variants:
            if len({digest for filename, digest, *_ in files if filename == name}) < minimum:
                raise Stop(f"{self.key} 约定的 {name} 至少要有 {minimum} 种不同内容")
        if self.output == "file" and not files:
            raise Stop(f"{self.key} 约定交付文件，请用 --file 核实")
        if isinstance(self.expected, int):
            if len(files) < self.expected:
                raise Stop(
                    f"{self.key} 约定至少交付 {self.expected} 份文件，实际收到 {len(files)} 份"
                )
        else:
            missing = Counter(self.expected) - Counter(f[0] for f in files)
            if missing:
                raise Stop(
                    f"{self.key} 缺少约定文件：{'、'.join(missing.elements())}。请逐份用 --file 核实"
                )


def permits_repeat(origin, *, accepted, withdrawn, whole):
    """Repairs can share an order's evidence. They cannot count as user orders."""
    return origin in ("brief", "request", "gap") and accepted and not withdrawn and whole


def scope_step(withdrawn, earlier, directive):
    """Return the governing decision, or None when this source link must be rejected."""
    if directive == "record":
        return withdrawn if earlier else None
    if earlier:
        return None
    if directive == "withdraw":
        return True
    if directive == "restore":
        return False
    return withdrawn


@dataclass(frozen=True)
class Agreement:
    """Each occurrence has an owner, including when the same words occur twice."""

    promises: tuple
    source: tuple
    owners: tuple
    withdrawn: frozenset
    prerequisites: frozenset

    @classmethod
    def read(cls, state, original=()):
        items = state["items"]
        # Accepting a file can create a future file check. It cannot rewrite
        # which delivery channel (if any) the user originally specified.
        declared = {p.key: p for p in original}
        source = tuple(state.get("anchors", ()))
        owners = [set() for _ in source]
        for key, positions in state.get("bindings", {}).items():
            for n in positions:
                owners[n - 1].add(key)
        return cls(
            tuple(
                Promise.from_item(k, r, declared.get(k))
                for k, r in items.items()
                if r["kind"] != "idea"
            ),
            source,
            tuple(map(frozenset, owners)),
            frozenset(
                k for k, r in items.items() if r.get("state") == "withdraw" and not r.get("auto")
            ),
            frozenset(
                (k, p) for k, r in items.items() if r["kind"] != "idea" for p in r.get("needs", ())
            ),
        )

    @property
    def orders(self):
        """Only user orders participate in ownership and duplicate detection."""
        return tuple(p for p in self.promises if p.origin != "bug")

    def aliases(self, key):
        """On older ledgers the same order could be entered twice under different IDs."""
        same = next((row for row in self.owners if key in row), ())
        if len(same) < 2:
            return frozenset()
        targets = {p.key: p.target for p in self.orders if p.key in same}
        return frozenset(
            owner
            for owner, target in targets.items()
            if owner != key and target == targets.get(key)
        )

    def distinct(self, key=None):
        """One occurrence can request several outcomes, but cannot grant the same one twice."""
        # Private repairs cite their parent's clause. They are not additional
        # user orders and may repeat a local check at several dependency levels.
        targets = {p.key: p.target for p in self.orders}
        for n, owners in enumerate(self.owners, 1):
            if len(owners) < 2 or (key is not None and key not in owners):
                continue
            seen = {}
            for owner in sorted(owners.intersection(targets)):
                target = targets[owner]
                if target in seen and (key is None or key in (seen[target], owner)):
                    raise Stop(
                        f"第 {n} 段中的 {seen[target]} 和 {owner} 指向同一结果。复验用 reopen，独立交付请在 accept 区分对象，重复委托须有新段号"
                    )
                seen[target] = owner

    def advance(self, state, event):
        """Only a scope event can add bindings. Inserting a gap must preserve each old link."""
        current = Agreement.read(state, self.promises)
        op = event["op"]
        if self == current:
            return self
        if (op == "adopt" and "part" not in event) or (not any(self.owners) and op == "finish"):
            return current  # Earlier records acquire their first source map.
        key = event.get("id")
        allowed = {key, *event.get("restates", {})}
        promises = self.promises
        withdrawn = set(self.withdrawn)
        needs = self.prerequisites
        directive = "link"
        if op == "adopt" and "part" in event:
            directive = "record"
            if current.source != self.source:
                raise Stop("补录不可修改原文")
        elif op == "add" and event["origin"] != "idea":
            current.distinct(key)
            row = event["item"]
            promises += (Promise.from_item(key, dict(row, origin=event["origin"])),)
            needs = needs.union((key, parent) for parent in row.get("needs", ()))
            if event["origin"] == "bug":
                needs = needs.union({(event["parent"], key)})
            elif "affects" in event:
                needs = needs.union((old, key) for old in event["affects"])
            else:
                needs = needs.union(
                    (old, key) for old in requirements.outputs(state["items"]) if old != key
                )
        elif op == "detach":
            needs = needs - {(key, event["parent"])}
        elif op == "withdraw":
            directive = "withdraw"
        elif op == "reopen" and "anchors" in event:
            directive = "restore"
        else:
            raise Stop("操作改变了原约定，请核对变更原文")
        positions = requirements.match(self.source, current.source)
        before = {n: self.owners[old - 1] for old, n in positions.items()}
        # The writer may process distinct items in any order. Each individual
        # item's governing instruction, however, only moves forward in the source.
        latest = {owner: n for n, owners in before.items() for owner in owners}
        for n, now in enumerate(current.owners, 1):
            previous = before.get(n, frozenset())
            if not previous <= now or not (now - previous) <= allowed:
                raise Stop(f"第 {n} 段的原始归属发生变化，请核对变更依据")
            for owner in now - previous:
                historical = n < latest.get(owner, 0)
                decision = scope_step(
                    owner in withdrawn, historical, directive if owner == key else "link"
                )
                if decision is None:
                    raise Stop(
                        f"{owner} 已有更晚的指令。先核对原文，旧指令仅用 adopt 补记，不能改变当前约定"
                    )
                if decision:
                    withdrawn.add(owner)
                else:
                    withdrawn.discard(owner)
        if (current.promises, current.withdrawn, current.prerequisites) != (
            promises,
            withdrawn,
            needs,
        ):
            raise Stop("原承诺、撤回范围或前置条件改变，本次操作未保存")
        return current


@dataclass(frozen=True)
class Attempt:
    key: str
    method: str
    build: str | None
    full: bool
    intent: str

    @property
    def retry_key(self):
        return self.key, self.method, self.build, self.full

    @property
    def external(self):
        return self.intent in ("work", "submit")


class Budget(Enum):
    fresh = "fresh"
    once = "once"
    exhausted = "exhausted"
    known = "known"


class Impact(Enum):
    unrelated = "unrelated"
    refused = "refused"
    live = "live"


def accumulate(budget, impact):
    """The exact table used in the Lean proof for arbitrary suffixes of observations."""
    if budget == Budget.known or impact == Impact.live:
        return Budget.known
    if impact == Impact.refused:
        return Budget.once if budget == Budget.fresh else Budget.exhausted
    return budget


def may_submit(budget):
    return budget in (Budget.fresh, Budget.once)


def files_of(entry):
    return tuple(tuple(f) for f in entry.get("files", ()))


def owned_files(attempt, files, promise, earlier):
    """Freeze ownership when evidence arrives. Sharing never transfers a prior duty."""
    if len(files) < 2:
        return files
    same, other = set(), set()
    minimum = 1
    for record in earlier:
        ours = record.attempt.key == attempt.key
        if ours:
            minimum = max(minimum, len(record.required))
        if record.attempt.build == attempt.build:
            # Equal copies at other locations and pre-location records cannot
            # establish that we are merely referencing someone else's output.
            (same if ours else other).update(f for f in record.required if len(f) == 3)
    separate = tuple(f for f in files if f not in other or f in same)
    if len(separate) == len(files):
        return files
    if isinstance(promise.expected, int):
        minimum = max(minimum, promise.expected)
    else:
        missing = Counter(promise.expected) - Counter(f[0] for f in separate)
        if missing:
            separate += tuple(f for f in files if f not in separate and f[0] in missing)
    # If multiple shared candidates could fill a required slot, keep them
    # together. Neither input order nor the first path is an ownership signal.
    return separate if len(separate) >= minimum else files


@dataclass(frozen=True)
class Observation:
    attempt: Attempt
    effect: str | None
    passed: bool
    files: tuple
    required: tuple

    def impact(self, action):
        if (self.attempt.key, self.attempt.build) != (action.key, action.build):
            return Impact.unrelated
        if action.build and self.effect in ("done", "observed"):
            return Impact.live
        if (self.effect == "absent" and self.attempt.intent == "submit"
                and self.attempt.retry_key == action.retry_key):
            return Impact.refused
        return Impact.unrelated

    @classmethod
    def result(cls, attempt, event, items, previous):
        """Only an accepted result for this target can establish a file obligation."""
        key = attempt.key
        row = items[key]
        passed = event["op"] == "pass" and row.get("state") == "pass"
        effect = event.get("effect")
        if event["op"] == "pass":
            if attempt.intent == "submit":
                effect = "done"
            elif attempt.intent == "read":
                effect = "observed"
        files = files_of(event) if passed else ()
        required = owned_files(attempt, files, Promise.from_item(key, row), previous)
        return cls(attempt, effect, passed, files, required)


def active_requests(state, identify):
    """Parked requests and foreground work have separate, stable identities."""
    requests = [r.get("pending") for r in state["items"].values()]
    requests.append(state.get("attempt"))
    actions = (identify(state, e) for e in requests if e)
    return tuple(sorted((a for a in actions if a.external), key=lambda a: a.key))


def seal(review):
    if isinstance(review, list):
        return tuple(tuple(sorted(row.items())) for row in review)
    return review


def accepted_items(state):
    """An automatic pause of a private repair preserves its existing evidence."""
    return frozenset(
        key
        for key, row in state["items"].items()
        if row.get("state") == "pass" or row.get("auto", [None])[0] == "pass"
    )


@dataclass(frozen=True)
class IndependentOrder:
    """Repeating a particular operation and owing a separate copy are distinct facts."""

    key: str
    predecessors: frozenset
    separate_from: frozenset


@dataclass(frozen=True)
class Facts:
    """A new value per transition. No reset operation exists on observations."""

    agreement: Agreement
    outcomes: tuple = ()
    outstanding: tuple = ()
    verdict: tuple | str | None = None
    valid: frozenset = frozenset()
    messages: tuple = ()
    literal: tuple = ()
    # Each independent occurrence retains the orders it repeats. A later
    # restatement or a different task label cannot transfer their receipts.
    independent_orders: tuple = ()

    def __deepcopy__(self, memo):
        return self  # Frozen values only. Never retain event or item dictionaries.

    def for_key(self, key):
        return (o for o in self.outcomes if o.attempt.key == key)

    def order_parts(self, key):
        """Keep the order's own words distinct from later decisions about it."""
        decisions = {
            n
            for message in self.messages
            for n, owner, role in message.claims
            if owner == key and role != "add"
        }
        return tuple(
            n
            for n, owners in enumerate(self.agreement.owners, 1)
            if key in owners and n not in decisions
        )

    def predecessors(self, target, words):
        """Resolve the object first. A clause can name several different recipients."""
        orders = self.agreement.orders
        parts = {p.key: self.order_parts(p.key) for p in orders}
        same = {
            key
            for key, indices in parts.items()
            if indices and tuple(self.agreement.source[n - 1] for n in indices) == words
        }
        keys = {p.key for p in orders if p.target == target} or same.copy()
        for order in self.independent_orders:
            key, prior = order.key, order.predecessors
            if key in keys or (key in same and not keys.isdisjoint(prior)):
                keys.add(key)
                keys.update(prior)
        if any(a.key in keys for a in self.outstanding):
            raise Stop("同一结果还有操作未确认。请先查原操作回执，不能换编号再做一遍")
        return [(p, parts[p.key], p.key in same) for p in orders if p.key in keys]

    def independent_repeat(self, event, parts):
        """An explicit, independent new occurrence of a whole verified request.

        Matching a condition, re-sending an old index or replaying a delta
        supplies no such evidence. Compare against the pre-event agreement.
        """
        prior = self.agreement.source
        supplied = tuple(event.get("anchors", ()))
        if (
            event.get("origin") != "request"
            or "part" not in event
            or event.get("affects") != []
            or supplied[: len(prior)] != prior
            or not parts
            or any(n < 1 or n > len(supplied) for n in parts)
        ):
            return False
        # The caller has selected positions within one live message. Other
        # clauses of that message may already have been assigned. Compare
        # only this order, in transcript order, to the preceding occurrence.
        words = tuple(supplied[n - 1] for n in sorted(parts))
        target = Promise.from_item(event["id"], event["item"]).target
        orders = self.predecessors(target, words)
        if not orders:
            return False
        # A receipt is about a specific occurrence. Neither a sibling in
        # the same sentence nor a long-closed first order proves the last one.
        latest = max(max(parts, default=0) for _, parts, _ in orders)
        if min(parts) <= latest:
            return False
        # A single clause shared by several recipients can be repeated for
        # those same recipients. Never manufacture a new owner on a used part.
        claimed = {k for n in parts if n <= len(prior) for k in self.agreement.owners[n - 1]}
        if claimed:
            old = next(
                (
                    ns
                    for p, ns, whole in orders
                    if whole and p.target == target and max(ns) == latest
                ),
                (),
            )
            if not old or len(old) != len(parts):
                return False
            targets = {p.key: p.target for p in self.agreement.orders}
            for earlier, current in zip(old, sorted(parts)):
                if current <= len(prior):
                    previous = {
                        targets[k] for k in self.agreement.owners[earlier - 1] if k in targets
                    }
                    if any(
                        targets.get(k) not in previous for k in self.agreement.owners[current - 1]
                    ):
                        return False
        settled = self.valid | self.agreement.withdrawn
        if any(p.key not in settled for p, _, _ in orders):
            return False
        return all(
            permits_repeat(
                order.origin,
                accepted=order.key in self.valid,
                withdrawn=order.key in self.agreement.withdrawn,
                whole=whole,
            )
            for order, parts, whole in orders
            if max(parts, default=0) == latest
        )

    def check_order(self, current, event, items):
        """Every intake route must justify a new order from the same source history."""
        key = event["id"]
        previous = self.agreement
        positions = requirements.match(previous.source, current.source)
        claimed = {old for old, new in positions.items() if key in current.owners[new - 1]}
        target = next(p.target for p in current.promises if p.key == key)
        repeated = any(p.target == target for p in previous.orders)
        selected = [n for n, owners in enumerate(current.owners, 1) if key in owners]
        if repeated and (
            event["origin"] == "gap"
            or (
                any(previous.owners[n - 1] for n in claimed)
                and not self.independent_repeat(event, selected)
            )
        ):
            raise Stop(
                "原有交付不能换编号重做。请用原编号复验，另一目标要区分对象，另一次委托用 origin:request 和独立的新段号"
            )
        words = tuple(current.source[n - 1] for n in selected)
        prior = self.predecessors(target, words if event["origin"] == "request" else ())
        if event["origin"] == "request" and repeated:
            # A new condition does not settle an existing delivery. Check
            # the earlier operation even when the new text is not identical.
            settled = self.valid | self.agreement.withdrawn
            if any(p.key not in settled for p, _, _ in prior):
                raise Stop("同一交付还有未验收的记录。请先用原编号核实，不能通过附加条件重复提交")
        return self.record_order(current, event, items, prior)

    def record_order(self, current, event, items, prior=None):
        """New decisions and converted history preserve the same copy obligation."""
        if event.get("affects") != []:
            return self.independent_orders
        key = event["id"]
        previous = self.agreement
        if prior is None:
            target = next(p.target for p in current.promises if p.key == key)
            words = tuple(text for text, owners in zip(current.source, current.owners) if key in owners)
            prior = self.predecessors(target, words if event["origin"] == "request" else ())
        # Independence is explicit. It does not depend on a repeated label or
        # identical words. Dependencies identify the source, not the destination.
        # A read-only check with no promised copy is excluded by check_copies.
        predecessors = frozenset(p.key for p, _, _ in prior)
        separate = frozenset(
            p.key
            for p in previous.orders
            if p.output != "result" or p.expected or artifacts.requires_file(items[p.key])
        )
        return self.independent_orders + (
            IndependentOrder(key, predecessors, separate | predecessors),
        )

    def check_copies(self, accepted, *, only=None):
        """A separately ordered copy owes its own destination, also after reopening."""
        promises = {p.key: p for p in self.agreement.promises}
        for order in self.independent_orders:
            key, earlier = order.key, order.separate_from
            if only is not None and key != only:
                continue
            if key not in self.valid or key not in accepted:
                continue
            promise = promises[key]
            if not accepted[key].required or (promise.output == "result" and not promise.expected):
                continue
            used = {
                place
                for k in earlier & self.valid
                if k in accepted
                for place in artifacts.places(accepted[k].required)
            }
            separate = tuple(f for f in accepted[key].required if len(f) == 3 and f[2] not in used)
            if not separate:
                raise Stop(f"{key} 约定另交一份，不能重复使用前一份的位置。请分别用 --file 核实")
            promise.check_files(separate)

    def local_rebuild(self, key, build):
        """A confirmed local operation may be repeated. A submission stays a submission."""
        generated = False
        for record in self.for_key(key):
            action = record.attempt
            if action.build != build or record.effect != "done":
                continue
            if action.intent == "submit":
                return False
            if action.intent == "work":
                generated = True
        return generated

    def budget(self, action):
        # The limit belongs to submissions. Local retries cannot spend it,
        # inherit it, or make it appear exhausted in the public view.
        if action.intent != "submit":
            return Budget.fresh
        result = Budget.fresh
        aliases = self.agreement.aliases(action.key)
        for observation in self.outcomes:
            previous = observation.attempt
            probe = replace(action, key=previous.key) if previous.key in aliases else action
            result = accumulate(result, observation.impact(probe))
        return result

    def authorize(self, action):
        if action.intent == "submit" and self.agreement.aliases(action.key):
            raise Stop("旧记录同一原文和结果有多个编号。用 mode:read 核实原操作，不能换编号重发")
        status = self.budget(action)
        if may_submit(status):
            return
        if status == Budget.known and action.intent == "submit":
            raise Stop("该版本已有结果，请用 verify:true 回读，不能重发")
        if status == Budget.exhausted:
            raise Stop("相同条件下此方法已有两次明确未生效的回执。请换方法或核实实际版本")

    def manifests(self, key):
        return (o for o in self.for_key(key) if o.files)

    def requirements(self, key):
        """Minimum copy counts for each digest. A move changes the display name, not the duty."""
        versions = {}
        for observation in self.manifests(key):
            build = observation.attempt.build
            required = versions.setdefault(build, {})
            slots = Counter()
            for name, digest, *_ in observation.required:
                slots[digest] += 1
                required[digest, slots[digest]] = name
        return versions

    def guidance(self, key):
        """Show the same constraints as the gate, without exposing local paths."""
        view = {}
        manifests = self.requirements(key)
        if manifests:
            view["prior_files"] = {
                build: list(slots.values()) for build, slots in manifests.items()
            }
        refused = {
            o.attempt.retry_key: o.attempt
            for o in self.for_key(key)
            if o.attempt.intent == "submit" and o.effect == "absent"
        }
        exhausted = [
            dict(method=action.method, build=action.build, full=action.full)
            for action in refused.values()
            if self.budget(action) == Budget.exhausted
        ]
        if exhausted:
            view["exhausted_methods"] = exhausted
        return view

    def verify_prior(self, items, key, build, event):
        """Reconstruct inputs from the ledger prefix that led to this operation."""
        files = files_of(event)
        self.require_files(key, build, files, prior=True)
        parents = artifacts.upstream(items, items[key].get("needs", ()))
        sources = {}
        for record in self.outcomes:
            attempt = record.attempt
            if attempt.build != build:
                continue
            if attempt.key == key and record.effect in ("done", "observed"):
                break
            if attempt.key in parents and record.passed:
                sources[attempt.key] = record.files
        earlier = [file for group in sources.values() for file in group]
        artifacts.match_inputs(earlier, files, event.get("derived"))

    def require_files(self, key, build, files, *, prior=False):
        """A new version can change bytes, not silently drop part of a delivery."""
        promise = next(p for p in self.agreement.promises if p.key == key)
        promise.check_files(files)
        current = Counter(f[1] for f in files)
        for version, slots in self.requirements(key).items():
            if prior and version != build:
                continue
            if version == build:
                missing = [name for (digest, n), name in slots.items() if current[digest] < n]
            else:
                missing = list(slots.values()) if len(files) < len(slots) else []
            if missing:
                raise Stop(
                    f"{key} 的历史交付清单未覆盖（{'、'.join(missing)}）。用 --file 逐份复验。"
                    "内容更新请用实际新版本。交付范围改变须按用户原文撤回旧项并登记新项"
                )
        # Content, name and location are observations of the same file. Moving a
        # directory must not allow a named output to take over another one's bytes.
        names = Counter(f[0] for f in files)
        contents = Counter((f[0], f[1]) for f in files)
        locations = {f[2]: f[1] for f in files if len(f) == 3}
        for old in self.manifests(key):
            if old.attempt.build == build:
                shared = contents & Counter((f[0], f[1]) for f in old.files)
                common = names & Counter(f[0] for f in old.files)
                for (name, _), copies in shared.items():
                    common[name] -= copies
                changed = list(common.elements())
                if changed:
                    raise Stop(
                        f"{key} 同版文件 {'、'.join(changed)} 的内容和文件名对应不上。"
                        "请核对原件，更新内容时使用实际新版本"
                    )
                for f in old.files:
                    if len(f) == 3 and f[2] in locations and locations[f[2]] != f[1]:
                        raise Stop(
                            f"{key} 同一版本的 {f[0]} 内容改变。核对文件位置或使用实际新版本"
                        )

    def advance(self, state, event, action, identify):
        op = event["op"]
        agreement = self.agreement.advance(state, event)
        independent = self.independent_orders
        if op == "add" and event["origin"] in ("gap", "request"):
            independent = self.check_order(agreement, event, state["items"])
        outstanding = list(self.outstanding)
        outcomes = self.outcomes
        valid = self.valid
        if action is not None and action.external:
            if op == "try":
                outstanding.append(action)
            else:
                if action not in outstanding:
                    raise Stop("回执不属于已登记的原操作")
                outstanding.remove(action)
        if action is not None and op != "try":
            result = Observation.result(action, event, state["items"], outcomes)
            if result.passed:
                self.require_files(action.key, action.build, result.files)
                valid = valid | {action.key}
            if result.effect or result.passed:
                outcomes += (result,)
        if op == "finish":
            verdict = seal(event["audit"])
        elif op in ("pause", "resume") or (op == "add" and event["origin"] == "idea"):
            verdict = self.verdict
        else:
            verdict = None
        updated = Facts(
            agreement,
            outcomes,
            tuple(sorted(outstanding, key=lambda a: a.key)),
            verdict,
            valid & accepted_items(state),
            requirements.record_messages(self.messages, self.agreement, agreement, state, event),
            requirements.preserve_original(
                self.literal, self.agreement.source, agreement.source, event
            ),
            independent,
        )
        updated.check(state, identify)
        return updated

    def check(self, state, identify):
        """A mutable progress row is not itself evidence. Compare before returning a view."""
        if self.agreement != Agreement.read(state, self.agreement.promises) or self.verdict != seal(
            state.get("review")
        ):
            raise Stop("原约定或验收结论与操作记录不符，请核对历史记录")
        if self.outstanding != active_requests(state, identify):
            raise Stop("待查回执与已登记操作不符，请先查原记录，不要重发")
        if self.valid != accepted_items(state):
            raise Stop("旧结论已失效，请重新验收，不能直接恢复通过状态")
        if isinstance(state.get("review"), list):
            artifacts.check_merged_files(state["items"], state["review"], self.outcomes)
        accepted = {}
        for fact in self.outcomes:
            key, build = fact.attempt.key, fact.attempt.build
            row = state["items"][key]
            if fact.effect in ("done", "observed") and build and not operations.known(row, build):
                raise Stop(f"{key} 的既有结果丢失，不能重新提交")
            if fact.passed:
                accepted[key] = fact
        self.check_copies(accepted)
        with_files = {fact.attempt.key for fact in self.outcomes if fact.files}
        for promise in self.agreement.promises:
            key = promise.key
            row = state["items"][key]
            expected = promise.output or ("file" if key in with_files else None)
            if row.get("output") != expected or (
                key in with_files and not artifacts.requires_file(row)
            ):
                raise Stop(f"{key} 的交付方式与原始约定或已验文件不符")
            if row.get("state") != "pass":
                continue
            evidence = accepted.get(key)
            if (
                not evidence
                or evidence.files != files_of(row)
                or evidence.attempt.build != row.get("build")
            ):
                raise Stop(f"{key} 的结果与实际验收记录不符，请重新核对")
            self.require_files(key, row.get("build"), files_of(row))
