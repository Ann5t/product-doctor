"""Replay immutable older events before applying the current acceptance rules."""

if __package__:
    from . import acceptance as a
    from . import artifacts, facts, operations, requirements
else:
    import acceptance as a
    import artifacts
    import facts
    import operations
    import requirements

SCHEMA = 17


def advance(state, event):
    """A new audit supersedes an inherited verdict, even if the text is identical."""
    a.apply_checked(state, event)
    if event.get("op") == "finish" or not state.get("review"):
        state.pop("_historical_review", None)


def replay(state, event):
    """Apply a row using its recorded format. The schema is not a CLI option."""
    event = event.copy()
    schema = event.pop("schema", None)
    a.require(
        schema is None or (type(schema) is int and schema in (14, 15, 16, SCHEMA)),
        "记录版本不支持，请核对历史或更新 Product Doctor 后再接续",
    )
    if schema != SCHEMA:
        event.pop("literal", None)
    if state is None:
        state = a.start(
            event, legacy="brief" not in event, replay=schema is None, tracked=schema == SCHEMA
        )
    else:
        previous = state.get("_schema", 0)
        a.require(previous <= (schema or 0), "记录版本不连续，请核对历史")
        if schema == SCHEMA:
            if previous < SCHEMA:
                activate(state, previous)
            advance(state, event)
        else:
            replay_old(state, event, schema, previous)
    state["_schema"] = schema or 0
    return state


def replay_old(state, event, schema, previous):
    """Index the accepted evidence before upgrading, including evidence later invalidated."""
    if schema in (None, 14, 15):
        remember_facts(state, event)
    if schema in (15, 16) and previous < 15:
        upgrade(state)
    if schema == 16 and previous < 16:
        upgrade_current(state)
    prior = None
    if "bindings" in state and event["op"] in ("add", "withdraw", "reopen"):
        prior = facts.Agreement.read(state)
    order = None
    if (event["op"] == "add" and event["origin"] in ("request", "gap")
            and event.get("affects") == []):
        order = facts.Facts(
            prior or facts.Agreement.read(state),
            messages=state.get("_messages", ()),
            independent_orders=state.get("_independent_orders", ()),
        )
    action = a.resolving(state, event)
    if schema in (None, 14):
        replay_prior(state, event, schema)
    else:
        if schema == 15:
            state["_v15"] = True
        a.apply_checked(state, event)
        state.pop("_v15", None)
    if order is not None:
        state["_independent_orders"] = order.record_order(
            facts.Agreement.read(state), event, state["items"]
        )
    if prior is not None:
        remember_scope(state, event, prior)
    elif "_messages" in state:
        state["_messages"] = requirements.settle_messages(state["_messages"], state, event)
    if action is not None:
        observation = facts.Observation.result(
            action, event, state["items"], state.get("_observations", ())
        )
        if observation.effect or observation.passed:
            state.setdefault("_observations", []).append(observation)


def remember_scope(state, event, prior):
    """Carry unfinished source occurrences even if another message arrived before upgrade."""
    now = facts.Agreement.read(state)
    if now.source == prior.source and now.owners == prior.owners:
        return
    state["_messages"] = requirements.record_messages(
        state.get("_messages", ()), prior, now, state, event
    )
    positions = requirements.match(prior.source, now.source)
    rulings = state.setdefault("_rulings", {})
    for key, (n, withdraw) in rulings.items():
        rulings[key] = (positions[n], withdraw)
    key = event["id"]
    if event["op"] in ("withdraw", "reopen"):
        before = {positions[n] for n, owners in enumerate(prior.owners, 1) if key in owners}
        added = set(state["bindings"][key]) - before
        if added and max(added) > rulings.get(key, (0,))[0]:
            rulings[key] = (max(added), event["op"] == "withdraw")


def restore_scope(state):
    """The last instruction in the original text controls, even on an old out-of-order write."""
    changed = False
    for key, (_, withdraw) in state.pop("_rulings", {}).items():
        row = state["items"][key]
        if withdraw == (row.get("state") == "withdraw" and "auto" not in row):
            continue
        if withdraw:
            operations.park_block(row)
        a.change_scope(state, key, "旧记录曾逆序登记，已按原文最后一条变更恢复范围", withdraw)
        if not withdraw:
            operations.restore_block(row)
        if state.get("first") == key:
            state.pop("first")
        changed = True
    if changed:
        state.pop("review", None)
        a.reconcile_defects(state)
        a.recheck_inputs(state["items"])


def current(state):
    previous = state.pop("_schema")
    if previous < SCHEMA:
        activate(state, previous)


def activate(state, previous):
    if state.get("anchors"):
        state["_legacy_parts"] = True
    if previous < 15:
        upgrade(state)
    if previous < 16:
        upgrade_current(state)
    restore_scope(state)
    outcomes = tuple(state.pop("_observations", ()))
    book = facts.Facts(
        facts.Agreement.read(state), outcomes, valid=facts.accepted_items(state),
        independent_orders=state.pop("_independent_orders", ()),
    )
    accepted = {o.attempt.key: o for o in outcomes if o.passed}
    items = state["items"]
    for key in a.order(items):
        row = items[key]
        if row.get("state") != "pass":
            continue
        try:
            book.check_copies(accepted, only=key)
            book.require_files(key, row.get("build"), facts.files_of(row))
            if row.get("files"):
                artifacts.check_files(items, row, row["files"], row.get("derived"))
        except a.Stop as exc:
            a.invalidate(items, key, "旧验收需要补验。" + str(exc))
            state.pop("review", None)
    a.protect_attempt(state, replay=False)
    a.recover_attempt(state)
    if isinstance(state.get("review"), list):
        try:
            artifacts.check_merged_files(items, state["review"], outcomes)
        except a.Stop:
            # Keep every valid observation. Only the old closing verdict
            # lacks an explanation for the missing independent destination.
            state.pop("review")
    if state.get("review"):
        state["_historical_review"] = True
    state["_facts"] = facts.Facts(
        book.agreement,
        outcomes,
        facts.active_requests(state, a.identify),
        facts.seal(state.get("review")),
        facts.accepted_items(state),
        state.pop("_messages", ()),
        independent_orders=book.independent_orders,
    )


def remember_facts(state, event):
    """Keep facts lost by older reductions without altering their accepted event order."""
    key = event.get("id")
    op = event.get("op")
    row = state["items"].get(key)
    if not row:
        return
    # Reinstating scope did not resolve a pre-existing environmental blocker.
    # Subsequent real work, a new obstacle, or restored connectivity supersedes it.
    held = state.setdefault("_suspended", {})
    if op == "withdraw" and row.get("state") == "block":
        held[key] = dict(evidence=row["evidence"], resume=row["resume"])
    elif op in ("try", "pass", "progress", "block") or (
        op == "reopen" and (row.get("state") == "block" or "receipt_block" in row)
    ):
        held.pop(key, None)
    if op != "pass" or not state.get("attempt"):
        return
    # Before v16, attachments could turn a remote result into a file.
    saved = state.setdefault("_remote_files", {})
    if event.get("files") and row.get("output") == "result":
        saved.setdefault(key, {})
    if key in saved:
        attempt = state["attempt"]
        build = a.version(attempt)
        if build:
            saved[key][build] = a.signature(attempt["method"], legacy=True)


def upgrade_current(state):
    """Recover the declaration without changing how earlier commands were interpreted."""
    for key, obstacle in state.pop("_suspended", {}).items():
        row = state["items"][key]
        attempt = state.get("attempt", {})
        if attempt.get("id") == key and attempt.get("interrupted"):
            row["pending"] = state.pop("attempt")
        field = "receipt_block" if "pending" in row else "scope_block"
        row.setdefault(field, obstacle)
        if field == "receipt_block":
            state.pop("review", None)
    for row in state["items"].values():
        if operations.restore_block(row):
            state.pop("review", None)
    for key, versions in state.pop("_remote_files", {}).items():
        row = state["items"][key]
        if row.get("output") != "file":
            continue
        row.update(output="result", file_required=True)
        for build, method in versions.items():
            if not operations.known(row, build):
                row.setdefault("observed_builds", {})[build] = method


def resume_prior(state):
    """Reassess the last old snapshot once, without changing historical revisions."""
    if not state.pop("prior_record", False) or "brief" not in state:
        return
    if isinstance(state.get("review"), str):
        # Earlier completed jobs had no source map or build requirement. Preserve the
        # historical verdict and its warning. A new review must meet today's rules.
        return
    items = state["items"]
    status = {k: r.get("state") for k, r in items.items()}
    a.reconcile_defects(state)
    a.recheck_inputs(items)
    for key in a.order(items):
        row = items[key]
        if row.get("state") != "pass" or not row.get("output"):
            continue
        try:
            artifacts.check_delivery_build(items, key, row.get("build"))
            if row.get("files"):
                artifacts.check_files(items, row, row["files"], legacy=True)
        except a.Stop as exc:
            a.invalidate(items, key, "旧记录需要重新核实。" + str(exc))
    a.protect_attempt(state, replay=False)
    a.recover_attempt(state)
    if any(row.get("state") != status[k] for k, row in items.items()):
        state.pop("review", None)


def replay_prior(state, event, schema):
    """Apply earlier rules first. Collect losses separately until the version boundary."""
    op = event["op"]
    key = event.get("id")
    saved = state.setdefault("_previous", {})
    if op == "block" and state.get("attempt"):
        attempt = state["attempt"]
        if not (attempt.get("interrupted") or attempt.get("verify")):
            saved.setdefault("uncertain", {})[key] = dict(attempt, interrupted=True)
    elif op == "try":
        saved.get("uncertain", {}).pop(key, None)
    if op == "pass" and state.get("attempt"):
        # Before explicit submission modes, a passed remote result may have been read only.
        attempt = state["attempt"]
        row = state["items"][key]
        if row.get("output") or event.get("files") or attempt.get("mode") == "read":
            operations.observed(
                row, a.version(attempt), a.signature(attempt["method"], legacy=True)
            )
    if op == "progress" and "effect" in event:
        attempt = state["attempt"]
        receipt = saved.setdefault("receipts", {}).setdefault(key, {})
        operations.record_effect(
            receipt,
            a.version(attempt),
            a.signature(attempt["method"]),
            event["effect"],
            event["evidence"],
        )
    if schema is None:
        a.require(state.get("prior_record"), "记录版本不连续，请核对历史")
        a.update(state, event, historical="brief" not in state, replay=True)
        return
    state["_v14"] = True
    resume_prior(state)
    if op == "add" and event.get("origin") in ("gap", "request") and "affects" not in event:
        items = state["items"]
        if not requirements.outputs(items) and any(
            row["kind"] == "idea" and row.get("output") for row in items.values()
        ):
            saved.setdefault("recheck", set()).update(
                k
                for k in requirements.active(items)
                if items[k].get("state") == "pass" or "sample" in items[k]
            )
    if op in ("pass", "reopen", "withdraw", "sample"):
        saved.get("recheck", set()).discard(key)
    a.apply_checked(state, event)
    state.pop("_v14")


def upgrade(state):
    """Translate only the final snapshot. No old revision is rewritten."""
    resume_prior(state)
    saved = state.pop("_previous", {})
    items = state["items"]
    for key, receipt in saved.get("receipts", {}).items():
        items[key].update(receipt)
    for key, attempt in saved.get("uncertain", {}).items():
        items[key].setdefault("pending", attempt)
    for key in saved.get("recheck", ()):
        a.invalidate(items, key, "旧记录只给可选想法追加了依赖。请核对变更后的实际结果")
        state.pop("review", None)
    a.recover_attempt(state)
