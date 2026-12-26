"""Exercise changes of scope through the real ledger, with positive and negative controls."""

from itertools import product
import os
import subprocess

from proofs.histories import plan, result
from proofs.records import BITS, attempt


def finish(job, raw, *outcomes, paths=()):
    audit = []
    for part, (key, build) in enumerate(outcomes, 1):
        entry = dict(part=part, id=key, seen=f"observed {part}", shared="same obligation")
        if build:
            entry.update(status="pass", build=build)
        else:
            entry["status"] = "withdraw"
        audit.append(entry)
    return job.send(dict(op="finish", request=raw, audit=audit), paths=paths)["complete"]


def promotions(task, p, root):
    # A non-delivery suddenly needs a version because a new deliverable depends on it.
    for i, (stamped, loss) in enumerate(product(BITS, repeat=2)):
        job = task(p, root, f"promote{i}", plan("draft"))
        send = attempt("draft", "r1", method="produce")
        if not stamped:
            send.pop("build")
        job.send(send)
        if loss:
            job.send(result("draft", "block", resume="connect"), result("draft", "reopen"))
        view = job.send(
            result("draft", "progress", effect="done"),
            dict(
                op="add",
                origin="request",
                source="scope",
                id="ship",
                request="ship",
                item=dict(accept="release", output="result", needs=["draft"]),
            ),
        )
        # Use the advice as presented to a caller. Never infer a version for an old receipt.
        proposal = view.get("next_step", {})
        expected = dict(op="try", id="draft", verify=True)
        if stamped:
            expected["build"] = "r1"
        allowed = job.accepts(attempt("draft", "r2", "substitute", verify=True))
        job.send(
            {**proposal, "method": "inspect draft", "why": "handoff", "yes": "reuse", "no": "fix"},
            result("draft", evidence="original checked"),
        )
        view = p.ledger(root, job.name)
        current = "r1" if stamped else "r2"
        if not stamped:
            job.send(attempt("draft", current), result("draft", evidence="current checked"))
        job.send(attempt("ship", current), result("ship"))
        yield (
            stamped,
            loss,
            proposal == expected,
            allowed,
            view["next"] == "draft",
            finish(job, "draft\nship", ("draft", current), ("ship", current)),
        )


def batches(task, p, root):
    # Move the target before or after confirmation. Full work must always have a sample.
    for i, (changed, late, loss) in enumerate(product(BITS, repeat=3)):
        job = task(
            p, root, f"scale{i}", plan("prep", "ship", ship=dict(output="result", needs=["prep"]))
        )
        job.send(attempt("prep", "r1"), result("prep"), attempt("ship", "r1", method="send"))
        if loss:
            job.send(result("ship", "block", resume="connect"), result("ship", "reopen"))
        job.send(result("ship", "progress", effect="done"))
        current = "r2" if changed else "r1"
        if late:
            job.send(
                attempt("ship", "r1", method="early sample", verify=True),
                result("ship", "sample", evidence="early read"),
            )
        job.send(result("prep", "reopen"), attempt("prep", current), result("prep"))
        full = attempt("ship", "r1", method="read batch", verify=True, full=True)
        early = job.accepts(full)
        job.send(
            attempt("ship", "r1", method="sample", verify=True),
            result("ship", "sample", evidence="current sample"),
        )
        sample = p.ledger(root, job.name)
        job.send(full, result("ship", evidence="batch checked"))
        target = p.ledger(root, job.name)
        if changed:
            job.send(attempt("ship", current, method="send"), result("ship"))
        yield (
            changed,
            late,
            loss,
            early,
            sample.get("verify_only", False),
            sample.get("sample_build") == "r1",
            target["next"] == "ship",
            finish(job, "prep\nship", ("prep", current), ("ship", current)),
        )


def instructions(task, p, root):
    for i, (pending, repeat, interruption) in enumerate(product(BITS, repeat=3)):
        job = task(p, root, f"scopeword{i}", plan("ship", ship=dict(output="result")))
        raw = "ship\nstop\nship"
        job.send(result("ship", "withdraw", request="stop"), result("ship", "reopen", request=raw))
        if pending:
            job.send(attempt("ship"))
        if interruption:
            job.send(dict(op="pause", evidence="hold"), dict(op="resume", evidence="return"))
        stale = job.accepts(result("ship", "withdraw", request="stop"))
        raw += "\n" + ("stop" if repeat else "cancel shipment")
        job.send(result("ship", "withdraw", request=raw))
        view = p.ledger(root, job.name)
        if pending:
            job.send(result("ship", "progress", effect="absent"))
        yield (
            pending,
            repeat,
            interruption,
            stale,
            "ship" in view.get("withdrawn", []),
            view.get("confirm_effect", False),
            finish(job, raw, *[("ship", None)] * 4),
        )


def known_results(task, p, root):
    package = root / "published.zip"
    package.write_bytes(b"stored")
    for i, (read, restart, file) in enumerate(product(BITS, repeat=3)):
        paths = [package] if file else []
        job = task(
            p, root, f"seen{i}", plan("ship", ship=dict(output="file" if file else "result"))
        )
        job.send(attempt("ship", "r1", mode="read" if read else "submit"))
        job.send(result("ship"), paths=paths)
        if restart:
            finish(job, "ship", ("ship", "r1"), paths=paths)
        job.send(result("ship", "reopen"))
        again = job.accepts(attempt("ship", "r1", method="resend", mode="submit"))
        same_method = job.accepts(attempt("ship", "r1", verify=True))
        job.send(attempt("ship", "r1", method="independent", verify=True))
        job.send(result("ship", evidence="seen again"), paths=paths)
        yield (
            read,
            restart,
            file,
            again,
            same_method,
            finish(job, "ship", ("ship", "r1"), paths=paths),
        )


def known_prerequisites(task, p, root):
    """Readback of an approval is authoritative even when it is not the final product."""
    for i, (declared, refused, linked, restart) in enumerate(product(BITS, repeat=4)):
        start = plan(
            "approval",
            "report",
            approval=dict(output="result") if declared else {},
            report=dict(output="result", needs=["approval"] if linked else []),
        )
        job = task(p, root, f"approval{i}", start)
        submit = attempt("approval", mode="submit", method="apply")
        if refused:
            job.send(submit, result("approval", "progress", effect="absent", evidence="denied"))
        job.send(
            attempt("approval", mode="read", method="status"),
            result("approval", evidence="approved outside the workflow"),
        )
        if restart:
            job.send(attempt("report"), result("report"))
            finish(job, "approval\nreport", ("approval", "r2"), ("report", "r2"))
        job.send(result("approval", "reopen"))
        view = p.ledger(root, job.name)
        retained = "r2" in view.get("observed_builds", [])
        retry = job.accepts(submit)
        changed = job.accepts(dict(submit, method="alternative channel"))
        duplicate = job.accepts(attempt("approval", verify=True, method="status"))
        job.send(
            attempt("approval", verify=True, method="download receipt"),
            result("approval", evidence="certificate matches the approval"),
        )
        if not restart or linked:
            how = dict(verify=True, method="read existing report") if restart else {}
            job.send(attempt("report", **how), result("report"))
        closed = finish(job, "approval\nreport", ("approval", "r2"), ("report", "r2"))
        yield declared, refused, linked, restart, retained, retry, changed, duplicate, closed


def handoffs(task, p, root):
    """Keep a single operation across registration, directory and evidence changes."""
    for i, (missing, attached, init) in enumerate(product(BITS, repeat=3)):
        folder = root / f"handoff{i}"
        folder.mkdir()
        source = "ship\ncheck" if missing else "ship"
        job = task(
            p, folder, "upload", dict(plan("ship", ship=dict(output="result")), request=source)
        )
        step = job.view.get("next_step", {})
        before = job.accepts(attempt("ship", "r1"))
        if missing:
            job.send(
                dict(
                    op="add",
                    origin="gap",
                    part=2,
                    id="check",
                    source="condition",
                    item=dict(accept="check"),
                ),
                attempt("check", "r1"),
                result("check"),
                attempt("ship", "r1"),
            )
        rev = job.view["rev"]
        if init:
            subprocess.run(
                ["git", "init", "--quiet"],
                cwd=folder,
                check=True,
                timeout=15,
                env={k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")},
            )
        saved = p.ledger(folder, job.name)
        file = folder / "copy.txt"
        file.write_bytes(b"checked")
        files = [file] if attached else []
        job.send(result("ship"), paths=files)
        view = job.send(result("ship", "reopen"))
        # The second submission needs a receipt even if the first had an attachment.
        if missing:
            job.send(result("check", "reopen"), attempt("check", "r2"), result("check"))
        job.send(attempt("ship", "r2"))
        discarded = job.accepts(result("ship", "stalled"))
        job.send(result("ship"), paths=files)
        audit = [dict(part=1, id="ship", build="r2", status="pass", seen="server entry")]
        if missing:
            audit.append(dict(part=2, id="check", build="r2", status="pass", seen="condition"))
        view2 = job.send(dict(op="finish", request=source, audit=audit), paths=files)
        yield (
            missing,
            attached,
            init,
            step.get("op") == "add",
            before,
            saved.get("rev") == rev and saved.get("action") == "inspect",
            view.get("output") == "result",
            view.get("file_required", False),
            discarded,
            view2["complete"],
        )


def parallel_receipts(task, p, root):
    """A later reply can arrive before or during an unrelated task."""
    for i, (active, done, repeat) in enumerate(product(BITS, repeat=3)):
        job = task(p, root, f"pair{i}", plan("ship", "local", ship=dict(output="result")))
        job.send(attempt("ship", "r1"))
        raw = "ship\nlocal\ncancel\n" + ("local" if repeat else "continue local")

        def stop(text):
            return result("ship", "withdraw", request=text, part=3, restates={"local": 4})

        wrong = job.accepts(stop("ship\nlocal\ncancel\nship"))
        job.send(stop(raw))
        if active:
            job.send(attempt("local", mode="read"))
        effect = "done" if done else "absent"
        reply = result("ship", "progress", effect=effect)
        job.send(dict(op="pause", evidence="wait"))
        paused = job.accepts(reply)
        job.send(dict(op="resume", evidence="continue"))
        before = p.ledger(root, job.name)
        accepted = job.accepts(reply)
        view = p.ledger(root, job.name)
        recorded = view.get("withdrawn_effects", {}).get("ship", {})
        same = view["next"] == before["next"] == "local" and before.get("attempt") == view.get(
            "attempt"
        )
        if not active:
            job.send(attempt("local", mode="read"))
        job.send(result("local"))
        yield (
            active,
            done,
            repeat,
            wrong,
            paused,
            accepted,
            recorded.get("effect") == effect,
            recorded.get("build") == "r1",
            same,
            finish(job, raw, ("ship", None), ("local", "r2"), ("ship", None), ("local", "r2")),
        )


def revivals(task, p, root):
    """Reactivating a dependency must not cure a network outage or hide other work."""
    for i, (parallel, stop_first, restored, done) in enumerate(product(BITS, repeat=4)):
        keys = ("local", "ship") if parallel else ("ship",)
        job = task(p, root, f"revive{i}", plan(*keys))
        job.send(
            result("ship", "first"),
            dict(
                op="add",
                id="fix",
                origin="bug",
                parent="ship",
                source="missing fix",
                item=dict(accept="repair", output="result"),
            ),
            attempt("fix", "r1"),
        )
        stop = result("ship", "withdraw", request="cancel")
        outage = result("fix", "block", evidence="offline", resume="reconnect")
        job.send(*([stop, outage] if stop_first else [outage, stop]))
        if restored:
            job.send(result("ship", "reopen", request="restore"))
        before = p.ledger(root, job.name)
        work = before.get("next") == "local"
        exclusive = not {before["next"], before.get("alternative")}.intersection(before["blocked"])
        if parallel:
            job.send(attempt("local", mode="read"), result("local"))
        if not restored:
            job.send(result("ship", "reopen", request="restore"))
        row = p.ledger(root, job.name)["items"]["fix"]
        blocked = row.get("state") == "block" and row.get("resume") == "reconnect"
        resumed = job.send(result("fix", "reopen"))
        job.send(
            result("fix", "progress", evidence="got reply", effect="done" if done else "absent")
        )
        if done:
            job.send(attempt("fix", "r1", method="read live version", verify=True))
        else:
            job.send(attempt("fix", "r1", method="retry confirmed absent"))
        job.send(result("fix"), attempt("ship", "r1"), result("ship"))
        raw = "\n".join([*keys, "cancel", "restore"])
        audit = [
            dict(
                part=i + 1,
                id=key,
                status="pass",
                build="r2" if key == "local" else "r1",
                seen=f"confirmed {key} {i}",
                shared="same target",
            )
            for i, key in enumerate([*keys, "ship", "ship"])
        ]
        audit.append(
            dict(part=len(keys), id="fix", status="pass", build="r1", seen="repair checked")
        )
        yield (
            parallel,
            stop_first,
            restored,
            done,
            work,
            exclusive,
            blocked,
            resumed.get("confirm_effect", False),
            job.send(dict(op="finish", request=raw, audit=audit))["complete"],
        )


def replacements(task, p, root):
    """The two halves of a single correction may straddle a response."""
    for i, (lookup, full, early) in enumerate(product(BITS, repeat=3)):
        job = task(p, root, f"replace{i}", plan("sync", "original", sync=dict(output="result")))
        change = "use guide instead"
        raw = "sync\noriginal\n" + change
        job.send(
            attempt("sync", mode="read" if lookup else "submit"),
            result("original", "withdraw", request=change, part=3),
        )
        add = dict(
            op="add",
            id="guide",
            origin="request",
            source="replace",
            part=3,
            request=raw if full else change,
            item=dict(accept="guide"),
            affects=[],
            reason="independent",
        )
        premature = job.accepts(add)
        if lookup or early:
            job.send(result("sync"))
        else:
            job.send(result("sync", "progress", effect="done", evidence="got response"))
        if lookup and not early:
            job.send(dict(op="pause", evidence="stop"), dict(op="resume", evidence="continue"))
        reused = job.accepts(dict(add, part=1))
        view = job.send(add)
        if not lookup and not early:
            job.send(attempt("sync", method="lookup", verify=True), result("sync"))
        job.send(attempt("guide"), result("guide"))
        audit = [
            dict(id="sync", status="pass", part=1, build="r2", seen="live result"),
            dict(id="original", status="withdraw", part=2, seen="old scope"),
            dict(id="original", status="withdraw", part=3, seen="canceled", shared="one change"),
            dict(id="guide", status="pass", part=3, build="r2", seen="guide verified"),
        ]
        yield (
            lookup,
            full,
            early,
            premature,
            reused,
            view["bindings"]["guide"] == [3],
            job.send(dict(op="finish", request=raw, audit=audit))["complete"],
        )


def sample_purpose(task, p, root):
    """A cached local sample cannot replace independent inspection of an existing output."""
    output = root / "published-sample.txt"
    output.write_bytes(b"actual report")
    for i, (sampled, verified, reset) in enumerate(product(BITS, repeat=3)):
        job = task(p, root, f"purpose{i}", plan("file", file=dict(output="file")))
        job.send(attempt("file", mode="read"))
        job.send(result("file"), paths=[output])
        job.send(result("file", "reopen"))
        full = attempt("file", verify=True, method="read through public link", full=True)
        if sampled:
            job.send(
                attempt("file", verify=verified, method="one output"), result("file", "sample")
            )
        if reset:
            job.send(result("file", "block", resume="new input"), result("file", "reopen"))
        view = p.ledger(root, job.name)
        ready = view.get("sample_build") == "r2" and view.get("sample_verify", False)
        accepted = job.accepts(full)
        if not accepted:
            job.send(
                attempt("file", verify=True, method="read header"),
                result("file", "sample", evidence="inspected a real download"),
                full,
            )
        job.send(result("file", evidence="all downloads verified"), paths=[output])
        yield (
            sampled,
            verified,
            reset,
            ready,
            accepted,
            finish(job, "file", ("file", "r2"), paths=[output]),
        )


def retries_after_refusal(task, p, root):
    """A negative receipt authorizes a retry, not an unbounded successful loop."""
    for i, (parallel, pause, outage, first_loss, second_loss, full) in enumerate(
        product(BITS, repeat=6)
    ):
        keys = ("ship", "local") if parallel else ("ship",)
        job = task(p, root, f"refused{i}", plan(*keys, ship=dict(output="result")))
        send = attempt("ship", method="send", full=full)
        if full:
            job.send(
                attempt("ship", mode="read", method="local preflight"),
                result("ship", "sample", evidence="one representative example worked"),
            )
        absent = result("ship", "progress", effect="absent", evidence="declined")
        raw = "\n".join(keys)

        def response(lost):
            if lost:
                job.send(
                    result("ship", "block", resume="receipt endpoint"), result("ship", "reopen")
                )
            return job.send(absent)

        job.send(send)
        response(first_loss)
        if pause:
            job.send(dict(op="pause", evidence="hold"), dict(op="resume", evidence="resume"))
        wrong_build = full and job.accepts(dict(send, build="r3"))
        again = job.accepts(send)
        view = response(second_loss)
        switched = view["next"] == "local"
        if parallel:
            job.send(attempt("local"), result("local"))
        switched_method = job.view["action"] == "change"
        repeated = job.accepts(send)
        blocked = True
        if outage:
            raw += "\ncancel\nrestore"
            view = job.send(
                result("ship", "block", resume="network"),
                result("ship", "withdraw", request="cancel"),
                result("ship", "reopen", request="restore"),
            )
            blocked = "ship" in view["blocked"] and view["next"] is None
            job.send(result("ship", "reopen"))
        job.send(attempt("ship", method="new channel"), result("ship"))
        verified = [(k, "r2") for k in keys] + ([("ship", "r2")] * 2 if outage else [])
        yield (
            parallel,
            pause,
            outage,
            first_loss,
            second_loss,
            full,
            wrong_build,
            again,
            switched,
            switched_method,
            repeated,
            blocked,
            finish(job, raw, *verified),
        )


def alignments(task, p, root):
    """A mixed-version repair must converge using the same release across reopen."""
    for i, (peer, order, flip) in enumerate(product(BITS, repeat=3)):
        goal, other = ("r1", "r2") if flip else ("r2", "r1")
        first, second = ("fix", "source") if order else ("source", "fix")
        keys = ["source", "ship"] + (["local"] if peer else [])
        meta = dict(ship=dict(output="result", needs=["source"]))
        if peer:
            meta["local"] = dict(output="result", kind="risk")
        job = task(p, root, f"align{i}", plan(*keys, **meta))
        if peer:
            job.send(attempt("local", goal), result("local"))
        job.send(
            dict(
                op="add",
                id="fix",
                origin="bug",
                parent="ship",
                source="repair",
                item=dict(accept="check"),
            )
        )

        def check(key):
            wrong = (key == "source") if peer else (key == "fix")
            args = dict(instead="verify independent preparation") if job.view["next"] != key else {}
            return job.send(attempt(key, other if wrong else goal, **args), result(key))

        check(first)
        view = check(second)
        expected = "source" if peer else "fix"
        step = view["next_step"]
        next_view = job.send(dict(step, evidence="align release"))
        proposal = next_view["next_step"]
        job.send(
            {**attempt(expected), **proposal},
            result(expected),
            attempt("ship", goal),
            result("ship"),
        )
        audit = [
            dict(part=j, id=k, seen="verified " + k, status="pass", build=goal)
            for j, k in enumerate(keys, 1)
        ]
        audit.append(dict(part=2, id="fix", seen="repair verified", status="pass", build=goal))
        yield (
            peer,
            order,
            flip,
            step == dict(op="reopen", id=expected),
            proposal.get("build") == goal,
            job.send(dict(op="finish", request="\n".join(keys), audit=audit))["complete"],
        )


def group_changes(task, p, root):
    """One clause may apply to two items on either side of a receipt."""
    for i, (dependent, done, full) in enumerate(product(BITS, repeat=3)):
        start = plan(
            "ship",
            "notify",
            ship=dict(output="result"),
            notify=dict(output="result", needs=["ship"] if dependent else []),
        )
        job = task(p, root, f"group{i}", start)
        raw = "ship\nnotify\ncancel both"
        job.send(
            attempt("ship"),
            result("ship", "withdraw", request="cancel both", part=3),
            result("ship", "progress", effect="done" if done else "absent"),
        )
        text = raw if full else "cancel both"
        reused = job.accepts(result("notify", "withdraw", request=text, part=1))
        view = job.send(result("notify", "withdraw", request=text, part=3))
        stale = job.accepts(attempt("notify"))
        audit = [
            dict(id=k, part=n, status="withdraw", seen=f"cancel {k} {n}", shared="same change")
            for k, n in (("ship", 1), ("notify", 2), ("ship", 3), ("notify", 3))
        ]
        yield (
            dependent,
            done,
            full,
            reused,
            view["bindings"]["notify"] == [2, 3],
            stale,
            job.send(dict(op="finish", request=raw, audit=audit))["complete"],
        )


def repeated_terms(task, p, root):
    """A new deliverable can repeat a condition. Every occurrence still needs an audit."""
    for i, (cancel, first, repeated) in enumerate(product(BITS, repeat=3)):
        raw = "alpha\noffline"
        start = dict(plan("a"), request=raw, bindings={"a": [1, 2]})
        job = task(p, root, f"terms{i}", start)
        terms = ["beta", "offline" if repeated else "local only"]
        if first:
            terms.reverse()
        if cancel:
            terms.insert(0, "stop alpha")
        extra = "\n".join(terms)
        raw += "\n" + extra
        if cancel:
            # The first event may only have carried the user's most recent message.
            job.send(result("a", "withdraw", request=extra, part=3))
        new = [4, 5] if cancel else [3, 4]
        add = dict(
            op="add",
            origin="request",
            id="b",
            source="second report",
            item=dict(accept="beta"),
            request=raw,
            part=new,
        )
        stale = job.accepts(dict(add, part=[2, new[0]]))
        borrowed = repeated and job.accepts(dict(add, part=new[0 if first else 1]))
        ambiguous = repeated and job.accepts(dict(add, request=extra))
        view = job.send(add)
        bound = view["bindings"]["b"] == new and not view.get("unbound_parts")
        if not cancel:
            job.send(attempt("a"), result("a"))
        job.send(attempt("b"), result("b"))
        previous = [("a", None)] * 3 if cancel else [("a", "r2")] * 2
        outcomes = previous + [("b", "r2")] * 2
        seen = []
        for n, (key, build) in enumerate(outcomes, 1):
            entry = dict(part=n, id=key, seen=f"item {n}", shared="one report")
            entry.update(dict(status="pass", build=build) if build else dict(status="withdraw"))
            seen.append(entry)
        seen.pop(new[0 if first else 1] - 1)
        missed = job.accepts(dict(op="finish", request=raw, audit=seen))
        yield (
            cancel,
            first,
            repeated,
            stale,
            borrowed,
            ambiguous,
            bound,
            missed,
            finish(job, raw, *outcomes),
        )


def change_window(task, p, root):
    """Sharing expires at the first new operation after resolving the interruption."""
    for i, (inflight, full, pause) in enumerate(product(BITS, repeat=3)):
        start = plan("a", "b", "c", "d", a=dict(output="result"))
        job = task(p, root, f"window{i}", start)
        clause = "stop sending the report"
        raw = start["request"] + "\n" + clause
        if inflight:
            job.send(attempt("a"))
        job.send(result("b", "withdraw", request=clause, part=5))
        if not inflight:
            job.send(attempt("a"))
        job.send(result("a"))
        if pause:
            job.send(dict(op="pause", evidence="wait"), dict(op="resume", evidence="ready"))
        job.send(attempt("c"))
        old = result("d", "withdraw", request=raw if full else clause, part=5)
        during = job.accepts(old)
        job.send(result("c"))
        after = job.accepts(old)
        # Run the same stored operations across both supported schema boundaries.
        # Prior events may be replayed, a fresh cancellation still needs a new source.
        migrated = []
        for schema in (14, 15):
            state = None
            for row in p.ledger(root, job.name, history=True):
                state = p.history_rules.replay(state, dict(row["event"], schema=schema))
            p.history_rules.current(state)
            try:
                p.apply_checked(state, p.requirements.capture(old, False))
            except p.Stop:
                migrated.append(False)
            else:
                migrated.append(True)
        raw += "\nstop preparing the manual"
        view = job.send(result("d", "withdraw", request=raw, part=6))
        separate = view["bindings"]["d"] == [4, 6]
        checked = finish(
            job, raw, ("a", "r2"), ("b", None), ("c", "r2"), ("d", None), ("b", None), ("d", None)
        )
        yield inflight, full, pause, during, after, *migrated, separate, checked


def copy_history(task, p, root):
    """A confirmed pair of separate copies cannot silently shrink to one."""
    for i, (separate, merge, explained, left, right) in enumerate(product(BITS, repeat=5)):
        work = root / f"copies{i}"
        work.mkdir()
        locations = []
        for name in ("east", "west", "moved"):
            path = work / name / "file.txt"
            path.parent.mkdir()
            path.write_bytes(b"observed")
            locations.append(path)
        a, b, c = locations
        east = [a]
        west = [b if separate else a]
        for attach, group in ((left, east), (right, west)):
            if attach:
                path = work / ("east.txt" if group is east else "west.txt")
                path.write_bytes(b"notes")
                group.append(path)
        job = task(
            p,
            work,
            "files",
            plan("east", "west", east=dict(output="file"), west=dict(output="file")),
        )
        for name, files in (("east", east), ("west", west)):
            job.send(attempt(name))
            job.send(result(name), paths=files)
        job.send(result("west", "reopen"), attempt("west"))
        west[0] = a if merge else c
        job.send(result("west", evidence="new inspection"), paths=west)
        audit = [
            dict(part=n, id=k, status="pass", build="r2", seen=f"destination {k}")
            for n, k in enumerate(("east", "west"), 1)
        ]
        if explained:
            audit[1]["shared"] = "one destination by current agreement"
        event = dict(op="finish", request="east\nwest", audit=audit)
        paths = list(dict.fromkeys(east + west))
        before = p.ledger(work, job.name)
        try:
            closed = job.send(event, paths=paths)["complete"]
        except p.Stop:
            if p.ledger(work, job.name) != before:
                raise ValueError("rejecting a missing copy altered the record")
            closed = False
        yield separate, merge, explained, left, right, closed
