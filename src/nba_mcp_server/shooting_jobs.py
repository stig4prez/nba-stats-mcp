"""One persistent queue per STIG_DB. One worker holds the adjacent OS lock."""

import asyncio
import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from datetime import date, timedelta

from . import full_slate, tracking

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
STAGE_TIMEOUT = 900


def path():
    return os.getenv("STIG_DB", "stig-slate.sqlite3")


def connect(*, worker_connection=False):
    # The worker takes sole ownership after setup in the executor. Keep lock
    # waits short for its subsequent synchronous checkpoints on the event loop.
    db = sqlite3.connect(
        path(), timeout=0.05 if worker_connection else 5, check_same_thread=not worker_connection
    )
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS shooting_jobs(
            day TEXT PRIMARY KEY, state TEXT DEFAULT 'queued', snapshot TEXT,
            total INTEGER DEFAULT 0, done INTEGER DEFAULT 0,
            failures INTEGER DEFAULT 0, due REAL DEFAULT 0, error TEXT);
        CREATE TABLE IF NOT EXISTS shooting_archive(
            run INTEGER PRIMARY KEY, day TEXT, archived REAL, snapshot TEXT);
        CREATE TABLE IF NOT EXISTS archived_rows(
            run INTEGER, position INTEGER, result TEXT, PRIMARY KEY(run,position));
        CREATE TABLE IF NOT EXISTS shooting_backups(
            id INTEGER PRIMARY KEY, day TEXT NOT NULL, payload TEXT,
            due REAL DEFAULT 0, digest TEXT);
        CREATE TABLE IF NOT EXISTS shooting_worker(
            id INTEGER PRIMARY KEY, heartbeat REAL);
        CREATE TABLE IF NOT EXISTS shooting_rows(
            day TEXT, position INTEGER, result TEXT, PRIMARY KEY(day, position));
    """)
    return db


def enqueue_backup(db, day):
    """Capture this run in the completion transaction before any refresh can archive it."""
    from .shooting_backups import read

    db.execute(
        "INSERT INTO shooting_backups(day,payload) VALUES(?,?)",
        (day, json.dumps(read(db, day))),
    )


def diagnostics(db):
    beat = db.execute("SELECT heartbeat FROM shooting_worker WHERE id=1").fetchone()
    return {
        "heartbeat": beat[0] if beat else None,
        "queue": dict(db.execute("SELECT state,count(*) FROM shooting_jobs GROUP BY state")),
    }


async def heartbeat(db):
    while True:
        with db:
            db.execute("INSERT OR REPLACE INTO shooting_worker VALUES(1,?)", (time.time(),))
        logger.info("STIG worker %s", diagnostics(db))
        await asyncio.sleep(30)


def control(day, action="status", offset=0):
    day = date.fromisoformat(day).isoformat()
    with closing(connect()) as db, db:
        if action == "refresh":
            db.execute("BEGIN IMMEDIATE")
            saved = db.execute(
                "INSERT INTO shooting_archive(day,archived,snapshot) SELECT day,?,snapshot FROM shooting_jobs WHERE day=? AND state='completed'",
                (time.time(), day),
            )
            if saved.rowcount:
                db.execute(
                    "INSERT INTO archived_rows SELECT ?,position,result FROM shooting_rows WHERE day=?",
                    (saved.lastrowid, day),
                )
                db.execute("DELETE FROM shooting_rows WHERE day=?", (day,))
                db.execute("DELETE FROM shooting_jobs WHERE day=?", (day,))
        if action in ("start", "refresh"):
            db.execute("INSERT OR IGNORE INTO shooting_jobs(day) VALUES(?)", (day,))
        if action == "resume":
            db.execute(
                """UPDATE shooting_jobs SET state='queued', failures=0, due=0,
                       error=NULL WHERE day=? AND state IN ('failed','retrying')""",
                (day,),
            )
        row = db.execute(
            """SELECT day,state,total,done,failures,error,due
                          FROM shooting_jobs WHERE day=?""",
            (day,),
        ).fetchone()
        result = dict(row) if row else {"day": day, "state": "unknown"}
        result["worker"] = diagnostics(db)
        result["archived_runs"] = [
            r[0] for r in db.execute("SELECT run FROM shooting_archive WHERE day=?", (day,))
        ]
        if not row:
            return result
        result.update(calibrated=False, dashboard="/stig/" + day)
        if action == "results":
            if offset < 0:
                raise ValueError("Negative offset")
            result["players"] = read_rows(db, day, offset, 20)
        return result


def archive(day, run, offset):
    if offset < 0:
        raise ValueError("Negative offset")
    with closing(connect()) as db:
        if not db.execute(
            "SELECT 1 FROM shooting_archive WHERE day=? AND run=?", (day, run)
        ).fetchone():
            raise ValueError("Unknown archived run")
        rows = db.execute(
            "SELECT result FROM archived_rows WHERE run=? AND position>=? ORDER BY position LIMIT 20",
            (run, offset),
        )
        return dict(day=day, archived_run=run, players=[json.loads(r[0]) for r in rows])


def read_rows(db, day, offset, limit):
    return [
        json.loads(r[0])
        for r in db.execute(
            """SELECT result FROM shooting_rows WHERE day=? AND position>=?
           ORDER BY position LIMIT ?""",
            (day, offset, limit),
        )
    ]


def candidates(snapshot):
    for team in sum(snapshot["games"], []):
        for p, row in zip(team["players"], team["scenarios"][0]["rows"], strict=True):
            if p["status"].lower() not in ("out", "suspended", "out for season"):
                yield team, p, row["MIN"]


async def project_one(item, season, cutoff, bulk):
    team, p, minutes = item
    pid = p.get("nba_id")
    result = dict(
        id=p["id"],
        source="Unavailable",
        verified_by=p.get("verified_by"),
        injury_source=p.get("injury_source"),
        scenario_minutes={
            str(s["out"][0]): next(r["MIN"] for r in s["rows"] if r["id"] == p["id"])
            for s in team["scenarios"][1:]
            if len(s["out"]) == 1
        },
        player=p["name"],
        team=team["team"],
        nba_id=pid,
        status=p["status"],
        minutes=minutes if p["games"] else None,
    )
    errors = []
    if not p["games"] or not minutes:
        errors.append("No supported positive rotation minutes")
    if not pid:
        errors.append("Unverified NBA identity")
    elif not bulk["logs"].get(pid):
        errors.append("Missing NBA history")
    if errors:
        return dict(result, missing=", ".join(errors))
    inputs = dict(
        player=pid,
        minutes=minutes,
        rotation_minutes=minutes,
        rotation_source="ESPN balanced rotation",
        defense_multiplier=team["matchup"]["3PT"],
    )
    if team.get("opponent"):
        inputs["opponent"] = team.get("opponent_id") or tracking.CODES.get(
            team["opponent"], team["opponent"]
        )
    absent = [
        x
        for x in team["players"]
        if x.get("nba_id")
        and x["status"].lower() in ("out", "suspended", "out for season")
        and x.get("weight")
    ]
    if absent:
        inputs["absent_teammate_id"] = max(absent, key=lambda x: x["weight"])["nba_id"]
    inputs.update(p.get("verified_factors", {}))
    if team.get("pace_multiplier"):
        inputs.setdefault("pace_multiplier", team["pace_multiplier"])
    model = (await tracking.predict([inputs], season, cutoff, bulk, shooting=True))[pid]
    if "3PT" not in model:
        return dict(result, missing=model["missing"]["3PT"])
    shot = model["3PT"]
    result["source"] = shot["source"]
    result["conditional_on_playing"] = p["status"].lower() in (
        "questionable",
        "doubtful",
        "day-to-day",
        "probable",
    )
    shot["factors"] = inputs
    shot["factor_source"] = p.get("factor_source")
    gaps = shot["missing_adjustments"]
    if p.get("verified_by") != "NBA roster":
        gaps.append("NBA roster confirmation")
    if "fatigue_multiplier" not in inputs:
        gaps.append("fatigue_multiplier")
    if team.get("pace_error") and "pace_multiplier" not in inputs:
        gaps.append(team["pace_error"])
    if bulk.get("zone_error"):
        gaps.append(bulk["zone_error"])
    if not shot["style"]:
        shot["missing_adjustments"].append("style_tracking")
    if p["status"].lower() == "unlisted":
        shot["missing_adjustments"].append("injury_status")
    if shot["reason"]:
        shot["missing_adjustments"].append("matched_distance_tracking")
    result["inputs"] = [
        label
        for label, enabled in (
            ("distance totals", not shot["reason"]),
            ("style", shot["style"]),
            ("zones", shot["zones"]),
            ("pace", "pace_multiplier" in inputs),
            ("role", "role_multiplier" not in gaps),
            ("defense", "defense_multiplier" in inputs),
            ("fatigue", "fatigue_multiplier" in inputs),
        )
        if enabled
    ]
    return dict(
        result,
        attempts=shot["attempts"],
        makes=shot["mean"],
        probabilities=shot["prob"],
        model=shot,
    )


async def process(db, job):
    day = job["day"]
    logger.info("STIG processing %s state=%s checkpoint=%s", day, job["state"], job["done"])
    target = date.fromisoformat(day)
    cutoff = (target - timedelta(days=1)).isoformat()
    year = target.year - int(target.month < 7)
    season = f"{year}-{str(year + 1)[-2:]}"
    with db:
        db.execute("UPDATE shooting_jobs SET state='running' WHERE day=?", (day,))
    snapshot = (
        json.loads(job["snapshot"])
        if job["snapshot"]
        else await asyncio.wait_for(full_slate.run(target, rotations_only=True), STAGE_TIMEOUT)
    )
    bulk = await asyncio.wait_for(tracking.inputs(season, cutoff), STAGE_TIMEOUT)
    bulk["shooting_cache"] = {}
    if not bulk["logs"]:
        raise RuntimeError("NBA history unavailable")
    if not job["snapshot"]:
        await asyncio.wait_for(tracking.identify(snapshot, season, bulk), STAGE_TIMEOUT)
        await tracking.context(snapshot, season, cutoff, bulk)
        # Optional operator-reviewed pregame factors keyed by date and NBA ID.
        source = os.getenv("STIG_FACTORS")
        if source:
            with open(source) as file:
                factors = json.load(file).get(day, {})
            for _, p, _ in candidates(snapshot):
                entry = factors.get(p.get("nba_id"), {})
                if entry.get("source"):
                    p["factor_source"] = entry["source"]
                    p["verified_factors"] = {
                        k: entry[k]
                        for k in ("pace_multiplier", "role_multiplier", "fatigue_multiplier")
                        if isinstance(entry.get(k), (int, float)) and 0 < entry[k] <= 3
                    }
        ids = [p["nba_id"] for _, p, _ in candidates(snapshot) if p.get("nba_id")]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate identity")
        with db:
            db.execute(
                "UPDATE shooting_jobs SET snapshot=?,total=? WHERE day=?",
                (json.dumps(snapshot), sum(1 for _ in candidates(snapshot)), day),
            )
    players = list(candidates(snapshot))
    for start in range(job["done"], len(players), 2):
        batch = []
        for item in players[start : start + 2]:
            await asyncio.sleep(0.25)
            row = await asyncio.wait_for(project_one(item, season, cutoff, bulk), STAGE_TIMEOUT)
            batch.append((day, start + len(batch), json.dumps(row, allow_nan=False)))
        with db:
            db.executemany("INSERT INTO shooting_rows VALUES(?,?,?)", batch)
            db.execute(
                """UPDATE shooting_jobs SET done=?,failures=0,error=NULL,due=0,
                       state=CASE WHEN total=? THEN 'completed' ELSE 'running' END
                       WHERE day=?""",
                (start + len(batch), start + len(batch), day),
            )
            if start + len(batch) == len(players):
                enqueue_backup(db, day)
        logger.info("STIG checkpoint %s %s/%s", day, start + len(batch), len(players))
    if not players:
        with db:
            db.execute("UPDATE shooting_jobs SET state='completed',error=NULL WHERE day=?", (day,))
            enqueue_backup(db, day)
    logger.info("STIG completed %s", day)


async def step(db):
    job = db.execute(
        """SELECT * FROM shooting_jobs WHERE state IN
        ('queued','running','retrying') AND due<=? ORDER BY rowid LIMIT 1""",
        (time.time(),),
    ).fetchone()
    if not job:
        return False
    try:
        await process(db, job)
    except Exception as exc:
        logger.exception("STIG job failed %s", job["day"])
        with db:
            db.execute(
                """UPDATE shooting_jobs SET failures=failures+1,error=?,
                state=CASE WHEN failures>=4 THEN 'failed' ELSE 'retrying' END,
                due=? + 130*(failures+1) WHERE day=?""",
                (type(exc).__name__, time.time(), job["day"]),
            )
    return True


def _lock_worker(lock):
    """Acquire until the caller closes this file. Never wait behind another worker."""
    if os.name == "nt":
        import msvcrt

        # Windows permits a range lock past EOF, including on an empty lock file.
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except PermissionError as exc:
            raise BlockingIOError("Worker lock unavailable") from exc
    else:
        import fcntl

        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


async def worker():
    logger.info("Starting STIG worker db=%s", path())
    while True:
        try:
            with open(path() + ".shooting.lock", "a") as lock:
                try:
                    _lock_worker(lock)
                except BlockingIOError:
                    logger.info("STIG worker lock held, waiting")
                else:
                    with closing(await asyncio.to_thread(connect, worker_connection=True)) as db:
                        beat = asyncio.create_task(heartbeat(db))
                        try:
                            while True:
                                if beat.done():
                                    beat.result()
                                if not await step(db):
                                    await asyncio.sleep(2)
                        finally:
                            beat.cancel()
                            await asyncio.gather(beat, return_exceptions=True)
        except Exception:
            logger.exception("STIG worker unavailable, retrying")
        await asyncio.sleep(5)


def dashboard_data(day):
    with closing(connect()) as db:
        row = db.execute("SELECT snapshot FROM shooting_jobs WHERE day=?", (day,)).fetchone()
        if row and row[0]:
            return json.loads(row[0])


def _dashboard_model(model):
    """Return display fields only, excluding raw feeds, errors and internal inputs."""
    adjustments = model.get("adjustments", {})
    style = adjustments.get("style_efficiency") or {}
    display = {
        key: model.get(key) for key in ("zones", "distance", "recent_distance", "style", "tracking_grade")
    }
    display["factors"] = {
        k: v for k, v in model.get("factors", {}).items() if k.endswith("_multiplier")
    }
    extra = {}
    if style:
        extra["style_efficiency"] = {
            "weight": style.get("weight"),
            **{
                kind: {k: style[kind].get(k) for k in ("FG3A", "FG3M")}
                for kind in ("catch", "pullup") if style.get(kind)
            },
        }
    for key, field in (("opponent_zone_efficiency", "deltas"), ("absence_proxy", "games")):
        if adjustments.get(key):
            extra[key] = {field: adjustments[key].get(field)}
    display["adjustments"] = extra
    return display


def progress(day, details=False):
    status = control(day)
    if status["state"] != "unknown":
        with closing(connect()) as db:
            status["players"] = [
                {k: v for k, v in r.items() if k != "model"}
                | ({"model": _dashboard_model(r["model"])} if details and r.get("model") else {})
                | {
                    "source": r.get("source") or r.get("model", {}).get("source") or "Unavailable",
                    "reason": r.get("model", {}).get("reason"),
                    "gaps": r.get("model", {}).get("missing_adjustments", []),
                }
                for r in read_rows(db, day, 0, status["done"])
            ]
        if details:
            from . import distance_grade
            from .slate_inputs import annotate

            distance_grade.annotate(day, status["players"])

            summary = annotate(day, status["players"])
            if summary:
                status["pregame"] = summary
    return status


if __name__ == "__main__":
    asyncio.run(worker())
