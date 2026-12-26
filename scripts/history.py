"""Replay immutable older events before applying the current acceptance rules."""

if __package__:
    from . import acceptance as a, artifacts, operations, requirements
else:
    import acceptance as a
    import artifacts
    import operations
    import requirements

SCHEMA = 16


def replay(state, event):
    """Apply a row using its recorded format. The schema is not a CLI option."""
    schema = event.pop("schema", None)
    a.require(schema in (None, 14, 15, SCHEMA), "记录版本较新，请更新 Product Doctor 后再接续")
    if state is None:
        state = a.start(event, legacy="brief" not in event, replay=schema is None)
    else:
        previous = state.get("_schema", 0)
        a.require(previous <= (schema or 0), "记录版本不连续，请核对历史")
        if schema != SCHEMA:
            remember_facts(state, event)
        if schema in (None, 14):
            replay_prior(state, event, schema)
        else:
            if previous < 15:
                upgrade(state)
            if previous < SCHEMA and schema == SCHEMA:
                upgrade_current(state)
            if schema == 15:
                state["_v15"] = True
            a.apply_checked(state, event)
            state.pop("_v15", None)
    state["_schema"] = schema or 0
    return state


def current(state):
    previous = state.pop("_schema")
    if previous < 15:
        upgrade(state)
    if previous < SCHEMA:
        upgrade_current(state)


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
                artifacts.check_files(items, row, row["files"])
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
