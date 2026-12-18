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


def connect():
    db = sqlite3.connect(path(), timeout=5)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS shooting_jobs(
            day TEXT PRIMARY KEY, state TEXT DEFAULT 'queued', snapshot TEXT,
            total INTEGER DEFAULT 0, done INTEGER DEFAULT 0,
            failures INTEGER DEFAULT 0, due REAL DEFAULT 0, error TEXT);
        CREATE TABLE IF NOT EXISTS shooting_worker(
            id INTEGER PRIMARY KEY, heartbeat REAL);
        CREATE TABLE IF NOT EXISTS shooting_rows(
            day TEXT, position INTEGER, result TEXT, PRIMARY KEY(day, position));
    """)
    return db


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
        if action == "start":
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
        if not row:
            return result
        result.update(calibrated=False, dashboard="/stig/" + day)
        if action == "results":
            if offset < 0:
                raise ValueError("Negative offset")
            result["players"] = read_rows(db, day, offset, 20)
        return result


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
        player=p["name"],
        team=team["team"],
        nba_id=pid,
        status=p["status"],
        minutes=minutes if p["games"] else None,
    )
    if not p["games"] or not minutes:
        return dict(result, missing="No supported positive rotation minutes")
    if not pid or not bulk["logs"].get(pid):
        return dict(result, missing="Missing verified identity or NBA history")
    inputs = dict(player=pid, minutes=minutes, defense_multiplier=team["matchup"]["3PT"])
    for field in ("pace_multiplier", "role_multiplier"):
        if field in p.get("verified_factors", {}):
            inputs[field] = p["verified_factors"][field]
    model = (await tracking.predict([inputs], season, cutoff, bulk, shooting=True))[pid]
    if "3PT" not in model:
        return dict(result, missing="Insufficient shooting data")
    shot = model["3PT"]
    if not shot["style"]:
        shot["missing_adjustments"].append("style_tracking")
    if p["status"].lower() == "unlisted":
        shot["missing_adjustments"].append("injury_status")
    if shot["reason"]:
        shot["missing_adjustments"].append("matched_distance_tracking")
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
        # Optional operator-reviewed pregame factors keyed by date and NBA ID.
        source = os.getenv("STIG_FACTORS")
        if source:
            with open(source) as file:
                factors = json.load(file).get(day, {})
            for _, p, _ in candidates(snapshot):
                entry = factors.get(p.get("nba_id"), {})
                if entry.get("source"):
                    p["verified_factors"] = {
                        k: entry[k]
                        for k in ("pace_multiplier", "role_multiplier")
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
        logger.info("STIG checkpoint %s %s/%s", day, start + len(batch), len(players))
    with db:
        db.execute("UPDATE shooting_jobs SET state='completed',error=NULL WHERE day=?", (day,))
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


async def worker():
    logger.info("Starting STIG worker db=%s", path())
    while True:
        try:
            import fcntl

            with open(path() + ".shooting.lock", "a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    logger.info("STIG worker lock held, waiting")
                else:
                    with closing(connect()) as db:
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


def progress(day):
    status = control(day)
    if status["state"] != "unknown":
        with closing(connect()) as db:
            status["players"] = [
                {k: v for k, v in r.items() if k != "model"}
                | {
                    "source": r.get("model", {}).get("source"),
                    "gaps": r.get("model", {}).get("missing_adjustments", []),
                }
                for r in read_rows(db, day, 0, status["done"])
            ]
    return status


if __name__ == "__main__":
    asyncio.run(worker())
