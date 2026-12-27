"""将本机旧进度一次转换为新版记录。默认不写入，不执行任务。"""

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
from contextlib import closing
from dataclasses import fields
from itertools import zip_longest
from pathlib import Path

if __package__:
    from . import acceptance as a
    from . import facts, history, requirements
    from . import verified_push as vcs
else:
    import acceptance as a
    import facts
    import history
    import requirements
    import verified_push as vcs


SCHEMA = history.SCHEMA
CORRUPT = "进度快照与原记录不符。请核对 --history 和切换前的备份，不要重复操作"
RECORDS = {
    cls.__name__: cls
    for cls in (
        facts.Facts,
        facts.Agreement,
        facts.Promise,
        facts.Attempt,
        facts.Observation,
        facts.IndependentOrder,
        requirements.Message,
        requirements.Junction,
    )
}
SEQUENCES = {cls.__name__: cls for cls in (list, tuple, set, frozenset)}


def unique(pairs):
    result = dict(pairs)
    a.require(len(result) == len(pairs), "JSON 中有重复的字段或事项")
    return result


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode("utf-8")).hexdigest()


def pack(value):
    """Preserve map order (task priority), sort unordered values only. No dynamic imports."""
    kind = type(value)
    if value is None or kind in (bool, int, str):
        return value
    if kind is dict:
        a.require(all(type(k) is str for k in value), CORRUPT)
        return {k: pack(v) for k, v in value.items()}
    if kind in SEQUENCES.values():
        values = [pack(v) for v in value]
        if kind in (set, frozenset):
            values.sort(key=encode)
        return [kind.__name__, values]
    a.require(kind in RECORDS.values(), CORRUPT)
    return [kind.__name__, {f.name: pack(getattr(value, f.name)) for f in fields(kind)}]


def unpack(value):
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is dict:
        return {k: unpack(v) for k, v in value.items()}
    a.require(type(value) is list and len(value) == 2 and type(value[0]) is str, CORRUPT)
    tag, payload = value
    if tag in SEQUENCES:
        a.require(type(payload) is list, CORRUPT)
        return SEQUENCES[tag](unpack(v) for v in payload)
    cls = RECORDS.get(tag)
    a.require(
        cls and type(payload) is dict and payload.keys() == {f.name for f in fields(cls)},
        CORRUPT,
    )
    return cls(**unpack(payload))


def restore(payload):
    try:
        state = unpack(json.loads(payload, object_pairs_hook=unique))
        a.require(type(state) is dict and type(state.get("_facts")) is facts.Facts, CORRUPT)
        a.require(encode(pack(state)) == payload, CORRUPT)
        return state
    except (ValueError, TypeError, RecursionError) as exc:
        raise a.Stop(CORRUPT) from exc


def snapshot(db, project, job):
    row = db.execute(
        "SELECT schema,rev,events,state,seal FROM snapshots WHERE project=? AND job=?",
        (project, job),
    ).fetchone()
    if row:
        schema, rev, events, payload, seal = row
        a.require(schema == SCHEMA and type(rev) is int and rev > 0, CORRUPT)
        a.require(digest([project, job, *row[:-1]]) == seal, CORRUPT)
        return rev, events, restore(payload)
    return 0, None, None


def move_snapshot(db, project, job, primary):
    """The only permitted key change is the same one as for the entire journal."""
    row = db.execute(
        "SELECT schema,rev,events,state FROM snapshots WHERE project=? AND job=?",
        (project, job),
    ).fetchone()
    if row:
        db.execute(
            "UPDATE snapshots SET project=?,seal=? WHERE project=? AND job=?",
            (primary, digest([primary, job, *row]), project, job),
        )


def load(db, project, job, upgraded):
    """Bind each snapshot to the exact original prefix. Interpret only new events after it."""
    base, checksum, state = snapshot(db, project, job) if upgraded else (0, None, None)
    rows = db.execute(
        "SELECT rev,event FROM steps WHERE project=? AND job=? ORDER BY rev", (project, job)
    )
    rev = 0
    events = hashlib.sha256()
    legacy = False
    for number, data in rows:
        a.require(type(number) is int and number == rev + 1, "进度记录不连续，请先核实")
        a.require(type(data) is str, "进度记录不是 JSON 文本，请核对原件")
        rev = number
        # Frame by byte length. Even whitespace changes in an old row are detectable.
        raw = data.encode("utf-8")
        events.update(len(raw).to_bytes(8, "big"))
        events.update(raw)
        if rev <= base:
            if rev == base:
                a.require(events.hexdigest() == checksum, CORRUPT)
            continue
        entry = json.loads(data, object_pairs_hook=unique)
        a.require(type(entry) is dict, "进度记录必须是 JSON 对象")
        if entry.get("schema") != SCHEMA:
            a.require(not upgraded, CORRUPT)
            a.require(rev == 1 or legacy, "记录版本不连续，请核对历史")
            legacy = True
        if legacy:
            # Transitional reader for databases that have not yet switched.
            state = history.replay(state, entry)
        else:
            a.require(type(entry.pop("schema")) is int, CORRUPT)
            if state is None:
                state = a.start(entry)
            else:
                history.advance(state, entry)
    a.require(rev >= base and state is not None, CORRUPT)
    if legacy:
        history.current(state)
    return rev, state, events.hexdigest(), legacy


def tables(db):
    names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    guard = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='current_writer' AND tbl_name='steps'"
    ).fetchone()
    a.require(("snapshots" in names) == bool(guard), CORRUPT)
    return names


def inventory(db):
    """Equivalent results before and after the switch have the same digest."""
    names = tables(db)
    upgraded = "snapshots" in names
    a.require("steps" in names, "未找到原始进度表，请核对本机记录")
    a.require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], CORRUPT)
    if upgraded:
        a.require(
            not db.execute(
                "SELECT project,job FROM snapshots EXCEPT SELECT project,job FROM steps LIMIT 1"
            ).fetchone(),
            CORRUPT,
        )
    entries, pending = [], []
    rows = db.execute("SELECT DISTINCT project,job FROM steps ORDER BY project,job")
    for project, job in rows:
        a.require(type(project) is str and project, CORRUPT)
        a.token(job)
        rev, state, events, legacy = load(db, project, job, upgraded)
        view = a.decision(state)
        a.check_view(state, view)
        record = pack(state)
        if legacy:
            payload = encode(record)
            a.require(restore(payload) == state, CORRUPT)
            values = [project, job, SCHEMA, rev, events, payload]
            pending.append((*values, digest(values)))
        entries.append(
            dict(
                project=project,
                job=job,
                rev=rev,
                events_digest=events,
                state_digest=digest(record),
                action=view["action"],
                complete=view["complete"],
                historical_review=bool(state.get("_historical_review")),
                blocked=view["blocked"],
                outstanding=[request.key for request in state["_facts"].outstanding],
            )
        )
    locations = {}
    for table in ("workdirs", "item_workdirs"):
        if table in names:
            locations[table] = db.execute(f"SELECT * FROM {table} ORDER BY 1,2,3").fetchall()
    return entries, digest([entries, locations]), pending


def backup(path, db):
    """Use a second reader while BEGIN IMMEDIATE excludes changes to the source."""
    folder = Path(tempfile.mkdtemp(prefix=f"backup-v{SCHEMA}-", dir=path.parent))
    staging = folder / "progress.partial"
    complete = folder / path.name
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
        with closing(sqlite3.connect(staging)) as copy:
            reader.backup(copy)
            # Keep the verified backup self-contained, even for a live WAL database.
            a.require(copy.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",), CORRUPT)
    with closing(sqlite3.connect(staging.as_uri() + "?mode=ro", uri=True)) as copy:
        a.require(copy.execute("PRAGMA quick_check").fetchall() == [("ok",)], CORRUPT)
        names = tables(db)
        a.require(names == tables(copy), CORRUPT)
        for table in ("steps", "workdirs", "item_workdirs"):
            if table in names:
                query = f"SELECT * FROM {table} ORDER BY 1,2,3"
                a.require(
                    all(x == y for x, y in zip_longest(db.execute(query), copy.execute(query))),
                    "备份与原件不符，未切换进度库",
                )
    staging.rename(complete)
    return str(complete)


def install(db, pending):
    db.execute("""CREATE TABLE snapshots (
        project TEXT, job TEXT, schema INTEGER NOT NULL, rev INTEGER NOT NULL,
        events TEXT NOT NULL, state TEXT NOT NULL, seal TEXT NOT NULL,
        PRIMARY KEY(project,job)) WITHOUT ROWID""")
    db.executemany("INSERT INTO snapshots VALUES (?,?,?,?,?,?,?)", pending)
    # Old clients also use BEGIN IMMEDIATE. A writer already waiting for the lock
    # must not resume with pre-upgrade rules once this transaction commits.
    db.execute(f"""CREATE TRIGGER current_writer BEFORE INSERT ON steps
        WHEN product_doctor_schema() != {SCHEMA}
        BEGIN SELECT RAISE(ABORT, 'Update Product Doctor before writing'); END""")


def migrate(*, apply=False, expect=None):
    path = vcs.user_file("progress.sqlite3", directory="product-doctor-state")
    result = dict(schema=SCHEMA, status="empty", tasks=[], pending=0, backup=None, digest=None)
    if not path.exists():
        a.require(expect is None, "找不到预检时的进度库，请重新核对用户目录")
        return result
    a.require(
        path.resolve().parent == path.parent.parent.resolve() / path.parent.name
        and path.stat().st_nlink == 1,
        "请核对用户级进度目录，不能迁移链接到其他位置的进度文件",
    )
    uri = path.as_uri() + ("?mode=rw" if apply else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        entries, proof, pending = inventory(db)
        a.require(expect is None or expect == proof, "进度与预检清单不符，请重新预检")
        result.update(
            tasks=entries,
            digest=proof,
            pending=len(pending),
            status="ready" if pending else "current",
        )
        if apply and pending:
            original = backup(path, db)
            install(db, pending)
            updated, check, remaining = inventory(db)
            a.require(not remaining and updated == entries and check == proof, CORRUPT)
            result.update(status="migrated", pending=0, backup=original)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="只读核对全部记录和快照")
    mode.add_argument("--apply", action="store_true", help="备份、转换、核对后一次切换")
    parser.add_argument("--expect", help="要求与预检返回的 digest 相符")
    args = parser.parse_args()
    try:
        result = migrate(apply=args.apply, expect=args.expect)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except a.Stop as exc:
        print(exc, file=sys.stderr)
    except (
        sqlite3.Error,
        OSError,
        ValueError,
        LookupError,
        TypeError,
        AttributeError,
        RecursionError,
    ):
        print(
            "无法核对进度或备份，请检查用户目录、可用空间和原始记录，再用 --check 核实。",
            file=sys.stderr,
        )
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
