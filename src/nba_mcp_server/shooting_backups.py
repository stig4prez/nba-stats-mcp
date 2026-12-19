"""Signed STIG result exports, insert-only recovery and private GitHub replication."""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import time
from contextlib import closing
from datetime import date
from pathlib import Path

import httpx
from starlette.responses import JSONResponse, Response

from . import shooting_jobs as jobs

log = logging.getLogger(__name__)
LIMIT = 16 * 1024 * 1024
ORIGINAL = "4a488ae6728d75b613718a25c95c723e5a1076c963d44fbb4e616bbaf0868fce"
DAY = "2026-12-18"
SCHEMA = "stig-3pt/v1"


class Conflict(Exception):
    pass


def require(condition):
    if not condition:
        raise ValueError("Invalid STIG backup")


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def validate(data, day):
    require(date.fromisoformat(day).isoformat() == day)
    require(set(data) == {"schema", "day", "state", "snapshot", "players", "total", "done"})
    require(data["schema"] == SCHEMA and data["state"] == "completed")
    snapshot, rows = data["snapshot"], data["players"]
    require(snapshot["date"] == data["day"] == day)
    require(isinstance(rows, list) and type(data["total"]) is int and type(data["done"]) is int)
    require(data["total"] == data["done"] == len(rows))
    require(isinstance(snapshot["games"], list) and all(len(g) == 2 for g in snapshot["games"]))
    teams = [t["team"] for pair in snapshot["games"] for t in pair]
    require(len(set(teams)) == len(teams))
    require(all(isinstance(team, str) and team for team in teams))
    for pair in snapshot["games"]:
        for team in pair:
            roster = [p["id"] for p in team["players"]]
            require(len(roster) == len(set(roster)))
            require(isinstance(team["matchup"], dict) and set(team["questionable"]) <= set(roster))
            for scenario in team["scenarios"]:
                require([r["id"] for r in scenario["rows"]] == roster)
                require(set(scenario["out"]) <= set(roster))
    expected = {}
    nba = set()
    for team, player, _ in jobs.candidates(snapshot):
        pid, nid = player["id"], player.get("nba_id")
        require(isinstance(pid, str) and pid.isdecimal() and pid not in expected)
        require(isinstance(player["name"], str) and player["name"].strip())
        if nid is not None:
            require(isinstance(nid, str) and nid.isdecimal() and nid not in nba)
            nba.add(nid)
        expected[pid] = (team["team"], player["name"], nid)
    require(len(rows) == len(expected))
    for p in rows:
        require(expected.pop(p["id"]) == (p["team"], p["player"], p["nba_id"]))
        require(isinstance(p["status"], str) and isinstance(p["source"], str))
        require(
            p["minutes"] is None or type(p["minutes"]) in (int, float) and 0 <= p["minutes"] <= 48
        )
        if "missing" in p:
            require(isinstance(p["missing"], str) and p["missing"])
            require(not {"makes", "attempts", "model", "probabilities"}.intersection(p))
            continue
        require(p["nba_id"] and p["minutes"])
        model, probs = p["model"], p["probabilities"]
        require(model["mean"] == p["makes"] and model["attempts"] == p["attempts"])
        require(
            all(type(p[k]) in (float, int) and math.isfinite(p[k]) for k in ("makes", "attempts"))
        )
        require(0 <= p["makes"] <= p["attempts"])
        require(model["prob"] == probs and len(probs) == 7)
        last = 1
        for k in range(1, 8):
            v = probs[f"{k}+"]
            require(type(v) in (int, float) and 0 <= v <= last)
            last = v


def completed(day, snapshot, rows, count):
    return dict(
        schema=SCHEMA,
        day=day,
        state="completed",
        snapshot=snapshot,
        players=rows,
        total=count,
        done=count,
    )


def read(db, day):
    job = db.execute("SELECT * FROM shooting_jobs WHERE day=?", (day,)).fetchone()
    if not job or job["state"] != "completed" or job["done"] != job["total"]:
        raise Conflict
    rows = [
        json.loads(r[0])
        for r in db.execute(
            "SELECT result FROM shooting_rows WHERE day=? ORDER BY position", (day,)
        )
    ]
    return completed(day, json.loads(job["snapshot"]), rows, job["total"])


def sign(data, key):
    raw = encode(data)
    return dict(payload=data, sha256=sha(raw), signature=hmac.digest(key, raw, "sha256").hex())


def parse(raw, day, key):
    require(len(raw) <= LIMIT)
    if day == DAY and sha(raw) == ORIGINAL:
        # PR #11 exported result objects only. Use the bundled slate for the dashboard.
        snapshot = json.loads(Path(__file__).with_name("dec18.json").read_bytes())
        data = completed(day, snapshot, [json.loads(line) for line in raw.splitlines()], 326)
    else:
        envelope = json.loads(raw)
        require(set(envelope) == {"payload", "sha256", "signature"})
        data = envelope["payload"]
        signed = sign(data, key)
        for k in ("sha256", "signature"):
            require(hmac.compare_digest(envelope[k], signed[k]))
    validate(data, day)
    return data


def restore(data, *, enqueue=True):
    day = data["day"]
    with closing(jobs.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM shooting_jobs WHERE day=?", (day,)).fetchone():
            if encode(read(db, day)) == encode(data):
                return "unchanged"
            raise Conflict
        if db.execute(
            "SELECT 1 FROM shooting_rows WHERE day=? UNION ALL SELECT 1 FROM shooting_archive WHERE day=?",
            (day, day),
        ).fetchone():
            raise Conflict
        db.execute(
            """INSERT INTO shooting_jobs(day,state,snapshot,total,done)
                    VALUES(?,'completed',?,?,?)""",
            (day, encode(data["snapshot"]).decode(), data["total"], data["done"]),
        )
        db.executemany(
            "INSERT INTO shooting_rows(day,position,result) VALUES(?,?,?)",
            ((day, i, encode(row).decode()) for i, row in enumerate(data["players"])),
        )
        require(encode(read(db, day)) == encode(data))
        if enqueue:
            jobs.enqueue_backup(db, day)
        return "restored"


def secret(name):
    value = os.getenv(name, "")
    return value.encode() if re.fullmatch("[0-9a-f]{64}", value) else None


def signing_key():
    key = secret("STIG_BACKUP_KEY")
    return key if key != secret("STIG_BACKUP_TOKEN") else None


def handle(day, raw, key):
    require(date.fromisoformat(day).isoformat() == day)
    if raw is not None:
        data = parse(raw, day, key)
        status = restore(data)
        return JSONResponse(
            dict(status=status, day=day, done=data["done"], sha256=sha(encode(data)))
        )
    with closing(jobs.connect()) as db:
        db.execute("BEGIN")
        data = read(db, day)
        validate(data, day)
        return Response(encode(sign(data, key)), media_type="application/json")


async def endpoint(request):
    token = secret("STIG_BACKUP_TOKEN")
    key = signing_key()
    headers = {"Cache-Control": "no-store"}
    if not token or not key:
        return Response(status_code=503, headers=headers)
    if not hmac.compare_digest(
        request.headers.get("authorization", "").encode(), b"Bearer " + token
    ):
        return Response(status_code=401, headers=headers)
    try:
        raw = None
        if request.method == "POST":
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > LIMIT:
                    return Response(status_code=413, headers=headers)
                raw.extend(chunk)
        response = await asyncio.to_thread(handle, request.path_params["day"], raw, key)
        response.headers.update(headers)
        return response
    except Conflict:
        return Response(status_code=409, headers=headers)
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        return Response(status_code=400, headers=headers)
    except Exception:
        log.error("STIG backup operation failed")
        return Response(status_code=503, headers=headers)


def repository(repo):
    require(
        re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", repo)
        and repo.split("/")[1] not in (".", "..")
    )
    return "https://api.github.com/repos/" + repo


def upload(repo, token, data, key):
    validate(data, data["day"])
    envelope = sign(data, key)
    body = encode(envelope)
    require(len(body) <= LIMIT)
    base = repository(repo)
    url = f"{base}/contents/stig/{data['day']}/{envelope['sha256']}.json"
    with httpx.Client(
        headers={"Authorization": "Bearer " + token}, timeout=30, trust_env=False
    ) as client:
        metadata = client.get(base)
        metadata.raise_for_status()
        require(metadata.json()["private"] is True)
        # No sha parameter: GitHub cannot replace an existing file.
        result = client.put(
            url,
            json={
                "message": "Save completed STIG slate " + data["day"],
                "content": base64.b64encode(body).decode(),
            },
        )
        if result.status_code not in (201, 409, 422):
            result.raise_for_status()
        check = client.get(url, headers={"Accept": "application/vnd.github.raw+json"})
        check.raise_for_status()
        require(check.content == body)
    return envelope["sha256"]


def replicate():
    key = signing_key()
    repo = os.getenv("STIG_BACKUP_REPO")
    token = os.getenv("STIG_GITHUB_TOKEN")
    if not (key and repo and token):
        return False
    with closing(jobs.connect()) as db:
        item = db.execute(
            "SELECT * FROM shooting_backups WHERE payload IS NOT NULL AND due<=? ORDER BY id LIMIT 1",
            (time.time(),),
        ).fetchone()
        if not item:
            return False
        try:
            digest = upload(repo, token, json.loads(item["payload"]), key)
        except Exception:
            log.warning("STIG backup pending for %s, retrying", item["day"])
            with db:
                db.execute(
                    "UPDATE shooting_backups SET due=? WHERE id=?", (time.time() + 120, item["id"])
                )
        else:
            with db:
                db.execute(
                    "UPDATE shooting_backups SET payload=NULL,digest=? WHERE id=?",
                    (digest, item["id"]),
                )
            log.warning("STIG backup verified %s %s", item["day"], digest)
        return True


async def sender():
    if not (signing_key() and os.getenv("STIG_BACKUP_REPO") and os.getenv("STIG_GITHUB_TOKEN")):
        log.warning("STIG external backups disabled. Pending backups remain local.")
        return
    while True:
        try:
            if await asyncio.to_thread(replicate):
                continue
        except Exception:
            log.error("STIG backup queue unavailable")
        await asyncio.sleep(5)


DEC18_DIGEST = "39742e1842788c9028ef7b3ea953b386c82870f06a05f05973d855d8a5a90887"


# Select the 119-row morning run only among the reviewed December 19 exports.
# A new digest must trigger manual selection again. Authentication stays in import_remote.
MORNING = "cf652ed8ffdb570192d3632373a176e91292461ffe5addcaea341a7907a5eb0d"
EARLIER = {
    "d35e305749e3284bbf9ec4287356eea41df8adb8eacab92fafa8262c6d8f65d1",
    "e93b98d23fd0f825c7589881495612b7743150cc22f308c531868808656ffc7f",
}


def protected_days():
    with closing(jobs.connect()) as db:
        return {
            row[0]
            for row in db.execute(
                "SELECT day FROM shooting_jobs UNION SELECT day FROM shooting_rows "
                "UNION SELECT day FROM shooting_archive"
            )
        }


async def download(client, url, limit=1024 * 1024):
    media = (
        "application/vnd.github.raw+json"
        if url.endswith(".json")
        else "application/vnd.github+json"
    )
    headers = {"Accept": media, "Accept-Encoding": "identity"}
    async with client.stream("GET", url, headers=headers) as response:
        response.raise_for_status()
        require(response.headers.get("Content-Encoding", "identity") == "identity")
        body = bytearray()
        async for chunk in response.aiter_bytes():
            require(len(body) + len(chunk) <= limit)
            body.extend(chunk)
        return body


def import_remote(body, day, digest, key):
    data = parse(body, day, key)
    require(sha(encode(data)) == digest)
    result = restore(data, enqueue=False)
    log.warning("STIG recovery %s %s rows=%d sha256=%s", day, result, data["done"], digest)


async def recover():
    started = time.monotonic()
    protected = await asyncio.to_thread(protected_days)
    log.warning("STIG database ready in %.3fs", time.monotonic() - started)
    key = signing_key()
    repo = os.getenv("STIG_BACKUP_REPO")
    token = os.getenv("STIG_GITHUB_TOKEN")
    if not (key and repo and token):
        log.warning("STIG recovery disabled: missing configuration")
        return

    base = repository(repo)
    root = base + "/contents/stig"
    async with httpx.AsyncClient(
        headers={"Authorization": "Bearer " + token}, timeout=5, trust_env=False
    ) as client:
        require(json.loads(await download(client, base))["private"] is True)
        entries = json.loads(await download(client, root))
        days = {
            e["name"]
            for e in entries
            if e["type"] == "dir" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", e["name"])
        }
        for day in sorted(days - protected, key=lambda d: (d == DAY, d), reverse=True):
            try:
                directory = f"{root}/{day}"
                files = json.loads(await download(client, directory))
                digests = {
                    e["name"][:-5]
                    for e in files
                    if e["type"] == "file" and re.fullmatch(r"[a-f0-9]{64}\.json", e["name"])
                }
                if day == DAY and DEC18_DIGEST in digests:
                    digest = DEC18_DIGEST
                elif day == "2026-12-19":
                    # Reject malformed entries, duplicates and incomplete listings as well.
                    if (
                        MORNING not in digests
                        or digests - EARLIER != {MORNING}
                        or len(files) != len(digests)
                    ):
                        log.warning("STIG recovery requires manual backup selection for %s", day)
                        continue
                    digest = MORNING
                elif len(digests) == 1:
                    digest = digests.pop()
                else:
                    log.warning("STIG recovery requires manual backup selection for %s", day)
                    continue
                body = await download(client, f"{directory}/{digest}.json", LIMIT)
                await asyncio.to_thread(import_remote, body, day, digest, key)
                del body
            except Exception as exc:
                log.warning("STIG recovery skipped %s (%s)", day, type(exc).__name__)
    log.warning("STIG recovery scan finished in %.3fs", time.monotonic() - started)
