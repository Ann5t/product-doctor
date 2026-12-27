"""Change one input at a time, exercising the same ledger used by progress.py."""

import os
from contextlib import contextmanager
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from proofs.histories import plan, result
from proofs.records import BITS, attempt


@contextmanager
def isolated_workspace():
    """Only a fresh workspace owns the right to write synthetic histories."""
    with TemporaryDirectory() as folder:
        root = Path(folder) / "workspace"
        root.mkdir()
        home = str(Path(folder) / "user")
        with patch.dict(os.environ, CODEX_HOME=home), patch.object(Task, "sandbox", home):
            yield root


class Task:
    sandbox = None

    def __init__(self, p, root, name, initial):
        self._ledger, self.stop = p.ledger, p.Stop
        self.root, self.name = root, name
        self.view = self.ledger(root, name, 0, initial)

    def ledger(self, root, *args, **kwargs):
        if not self.sandbox or self.sandbox != os.environ.get("CODEX_HOME"):
            raise RuntimeError("Run the scenario inside isolated_workspace()")
        return self._ledger(root, *args, **kwargs)

    def send(self, *events, paths=()):
        for event in events:
            if self.view.get("lesson") and event["op"] == "pass":
                event["applied"] = "checked the actual release"
            self.view = self.ledger(self.root, self.name, self.view["rev"], event, paths=paths)
        return self.view

    def accepts(self, event, *, paths=()):
        before = self.ledger(self.root, self.name)
        try:
            self.send(event, paths=paths)
        except self.stop:
            if self.ledger(self.root, self.name) != before:
                raise ValueError("rejected event changed the previous decision")
            return False
        return True


def impacts(p, root):
    # A future idea may itself mention a file. It is never today's delivery.
    for i, (output, extra, scope) in enumerate(
        product(BITS, ("none", "plain", "file", "result"), ("auto", "only", "apart"))
    ):
        initial = plan("total", total={"output": "result"} if output else {})
        if extra != "none":
            idea = dict(kind="idea", accept="optional print")
            if extra != "plain":
                idea["output"] = extra
            initial["items"]["later"] = idea
        job = Task(p, root, f"impact{i}", initial)
        job.send(attempt("total"), result("total"))
        event = dict(
            op="add",
            id="rate",
            origin="request",
            source="change",
            request="rate",
            item=dict(accept="new rate"),
        )
        if scope != "auto":
            event.update(affects=["total"] if scope == "only" else [], reason="declared scope")
        accepted = job.accepts(event)
        if accepted:
            job.send(attempt("rate", "r3"), result("rate"))
        state = p.ledger(root, job.name)
        links = [k for k, v in state["items"].items() if "rate" in v.get("needs", [])]
        correct = links == (["total"] if state["remaining"] else [])
        yield output, extra, scope, accepted, state["next"] == "total", correct


def clauses(p, root):
    for i, (later, cover, audit) in enumerate(product(BITS, BITS, BITS)):
        raw = "manual\nexport\noffline"
        parts = [2, 3] if cover else [2]
        if later:
            job = Task(p, root, f"parts{i}", plan("manual"))
            job.send(
                dict(
                    op="add",
                    origin="request",
                    id="export",
                    request="export\noffline",
                    source="extra",
                    part=parts,
                    item=dict(accept="export"),
                )
            )
        else:
            initial = plan("manual", "export")
            initial.update(request=raw, bindings=dict(manual=[1], export=parts))
            job = Task(p, root, f"parts{i}", initial)
        job.send(attempt("manual"), result("manual"), attempt("export"), result("export"))
        entries = [
            dict(
                part=n,
                id="manual" if n == 1 else "export",
                seen=f"condition {n}",
                status="pass",
                build="r2",
                shared="same capability",
            )
            for n in range(1, 4 if audit else 3)
        ]
        job.accepts(dict(op="finish", request=raw, audit=entries))
        yield later, cover, audit, p.ledger(root, job.name)["complete"]


def versions(p, root):
    for i, (loss, done, bug) in enumerate(product(BITS, repeat=3)):
        job = Task(p, root, f"version{i}", plan("ship", ship=dict(output="result")))
        job.send(attempt("ship", "r1", method="publish"))
        if loss:
            job.send(result("ship", "block", resume="reconnect"), result("ship", "reopen"))
        job.send(result("ship", "progress", effect="done" if done else "absent"))
        change = (
            dict(origin="bug", parent="ship") if bug else dict(origin="request", request="change")
        )
        job.send(
            dict(op="add", id="fix", source="new work", item=dict(accept="change"), **change),
            attempt("fix"),
            result("fix"),
        )
        if done:
            job.send(
                attempt("ship", "r1", method="read original", verify=True),
                result("ship", evidence="original visible"),
            )
        readback = p.ledger(root, job.name)
        ready = readback["action"] == "work" and readback["next"] == "ship"
        job.send(
            attempt("ship", "r2", method="publish"), result("ship", evidence="new version visible")
        )
        current = p.ledger(root, job.name)
        yield (
            loss,
            done,
            bug,
            ready,
            current["items"]["ship"].get("build") == "r2",
            current["action"] == "review",
        )


def reports(p, root):
    """A replacement may use the original build only if it never took effect."""
    routes = ("pending", "accepted", "early", "late", "missing", "missingLate")
    for prior, changed in ((False, False), (False, True), (True, True)):
        for route in routes:
            initial = plan("ship", ship=dict(output="result"))
            job = Task(p, root, f"receipt{int(prior)}x{int(changed)}{route}", initial)
            job.send(attempt("ship", "r1", method="original"))
            if prior:
                job.send(result("ship", evidence="first submitted"))
            job.send(result("ship", "withdraw", request="stop"))
            if not prior:
                job.send(result("ship", "progress", effect="absent", evidence="first absent"))
            current = "r2" if changed else "r1"
            job.send(
                result("ship", "reopen", request="resume publication"),
                attempt("ship", current, method="publish again"),
            )
            receipt = result(
                "ship",
                "progress",
                evidence="second response",
                effect="absent" if route.startswith("missing") else "done",
            )
            if route == "accepted":
                job.send(result("ship", evidence="second response"))
            if route in ("early", "missing"):
                job.send(receipt)
            job.send(result("ship", "withdraw", request="cancel replacement"))
            if route in ("late", "missingLate"):
                job.send(receipt)
            view = p.ledger(root, job.name)
            last = view.get("withdrawn_effects", {}).get("ship", {})
            confirmed = view.get("withdrawn_applied", {}).get("ship", [])
            yield (
                prior,
                changed,
                route,
                "ship" in view.get("pending_effects", []),
                last.get("effect", "unknown"),
                not last
                or (last.get("build") == current and last.get("evidence") == "second response"),
                "r1" in confirmed,
                "r2" in confirmed,
            )


def changes(p):
    from proofs.continuity import (
        added_terms,
        additional_copies,
        annotations,
        boundaries,
        chronology,
        coherent,
        concurrent_orders,
        correspondence,
        delayed_changes,
        derivative,
        distinct_verbs,
        distribution,
        first_files,
        gaps,
        historical_files,
        initial_places,
        intake,
        manifest_histories,
        many_places,
        messages,
        mixed_orders,
        new_orders,
        occurrences,
        other_files,
        paired_deliveries,
        predecessors,
        propagation,
        reaffirmed,
        regenerations,
        renewed,
        repair_names,
        routes,
        same_recipients,
        scoped,
        shared_directives,
        source_deliveries,
        sources,
        targets,
        upgrade_decisions,
        variant_sets,
        witnesses,
    )
    from proofs.contracts import (
        alignments,
        batches,
        change_window,
        copy_history,
        group_changes,
        handoffs,
        instructions,
        known_prerequisites,
        known_results,
        parallel_receipts,
        promotions,
        repeated_terms,
        replacements,
        retries_after_refusal,
        revivals,
        sample_purpose,
    )

    with isolated_workspace() as root:
        for label, cases in (
            ("impact", impacts),
            ("parts", clauses),
            ("versions", versions),
            ("reports", reports),
        ):
            yield label, list(cases(p, root))
        for label, cases in (
            ("promotions", promotions),
            ("batches", batches),
            ("instructions", instructions),
            ("knownResults", known_results),
            ("knownPrerequisites", known_prerequisites),
            ("handoffs", handoffs),
            ("parallelReceipts", parallel_receipts),
            ("revivals", revivals),
            ("replacements", replacements),
            ("refusals", retries_after_refusal),
            ("samplePurpose", sample_purpose),
            ("alignments", alignments),
            ("groupChanges", group_changes),
            ("copyHistory", copy_history),
            ("repeatedTerms", repeated_terms),
            ("changeWindow", change_window),
            ("manifests", manifest_histories),
            ("occurrences", occurrences),
            ("intake", intake),
            ("correspondence", correspondence),
            ("messages", messages),
            ("witnesses", witnesses),
            ("propagation", propagation),
            ("pairedDeliveries", paired_deliveries),
            ("chronology", chronology),
            ("upgradeDecisions", upgrade_decisions),
            ("firstFiles", first_files),
            ("boundaries", boundaries),
            ("sources", sources),
            ("distribution", distribution),
            ("gaps", gaps),
            ("routes", routes),
            ("newOrders", new_orders),
            ("filings", annotations),
            ("derivative", derivative),
            ("targets", targets),
            ("jointOrders", concurrent_orders),
            ("variantSets", variant_sets),
            ("renewed", renewed),
            ("scopeBindings", scoped),
            ("regenerations", regenerations),
            ("delayedChanges", delayed_changes),
            ("coherent", coherent),
            ("reaffirmed", reaffirmed),
            ("predecessors", predecessors),
            ("additionalCopies", additional_copies),
            ("mixedOrders", mixed_orders),
            ("sameRecipients", same_recipients),
            ("manyPlaces", many_places),
            ("repairNames", repair_names),
            ("otherFiles", other_files),
            ("initialPlaces", initial_places),
            ("sourceDeliveries", source_deliveries),
            ("distinctVerbs", distinct_verbs),
            ("addedTerms", added_terms),
            ("historicalFiles", historical_files),
            ("sharedDirectives", shared_directives),
        ):
            yield label, list(cases(Task, p, root))
