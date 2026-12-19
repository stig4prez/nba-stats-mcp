import asyncio
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from nba_mcp_server import server
from nba_mcp_server import shooting_backups as b
from nba_mcp_server import shooting_jobs as jobs

URL = "/admin/stig/2026-12-18/backup"
TOKEN = "a" * 64
AUTH = {"Authorization": "Bearer " + TOKEN}


@pytest.fixture
async def client(tmp_path, monkeypatch):
    monkeypatch.setenv("STIG_DB", str(tmp_path / "new.db"))
    monkeypatch.setenv("STIG_BACKUP_TOKEN", TOKEN)
    monkeypatch.setenv("STIG_BACKUP_KEY", "b" * 64)
    monkeypatch.delenv("STIG_GITHUB_TOKEN", raising=False)
    transport = httpx.ASGITransport(app=server.mcp.streamable_http_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c


def sample():
    games = []
    rows = []
    for n in ("1", "2"):
        p = dict(id=n, nba_id=None, status="Unlisted", name="Player " + n)
        games.append(
            dict(
                team=n,
                players=[p],
                matchup={},
                questionable=[],
                scenarios=[dict(out=[], rows=[dict(id=n, MIN=0)])],
            )
        )
        rows.append(
            dict(
                id=n,
                team=n,
                nba_id=None,
                status=p["status"],
                player=p["name"],
                source="Unavailable",
                minutes=0,
                missing="Unverified NBA identity",
            )
        )
    return b.completed(b.DAY, dict(date=b.DAY, games=[games]), rows, 2)


async def test_auth_and_size(client, monkeypatch):
    assert (await client.get(URL)).status_code == 401
    assert (await client.post(URL, headers={"Authorization": "Bearer bad"})).status_code == 401
    monkeypatch.setattr(b, "LIMIT", 10)
    assert (await client.post(URL, content=b"x" * 11, headers=AUTH)).status_code == 413
    monkeypatch.delenv("STIG_BACKUP_TOKEN")
    assert (await client.get(URL, headers=AUTH)).status_code == 503


async def test_reject_invalid(client):
    for field, value in (
        ("schema", "bad"),
        ("total", 1),
        ("state", "running"),
        ("day", "2026-12-19"),
    ):
        data = sample()
        data[field] = value
        assert (
            await client.post(URL, json=b.sign(data, b.signing_key()), headers=AUTH)
        ).status_code == 400
    for field, value in (("id", "2"), ("player", "Unknown"), ("nba_id", "123"), ("team", "other")):
        data = sample()
        data["players"][0][field] = value
        assert (
            await client.post(URL, json=b.sign(data, b.signing_key()), headers=AUTH)
        ).status_code == 400
    for field in ("sha256", "signature"):
        doc = b.sign(sample(), b.signing_key())
        doc[field] = "0" * 64
        assert (await client.post(URL, json=doc, headers=AUTH)).status_code == 400
    assert jobs.control(b.DAY)["state"] == "unknown"


async def test_rollback_and_conflict(client):
    with closing(jobs.connect()) as db:
        db.execute("""CREATE TRIGGER fail BEFORE INSERT ON shooting_rows WHEN NEW.position=1
                    BEGIN SELECT RAISE(ABORT,'injected'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        b.restore(sample())
    with closing(jobs.connect()) as db:
        for table in ("shooting_jobs", "shooting_rows", "shooting_backups"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        db.execute("DROP TRIGGER fail")
    doc = b.sign(sample(), b.signing_key())
    assert (await client.post(URL, json=doc, headers=AUTH)).json()["status"] == "restored"
    assert (await client.get(URL, headers=AUTH)).json() == doc
    other = sample()
    other["players"][0]["missing"] = "Different"
    assert (
        await client.post(URL, json=b.sign(other, b.signing_key()), headers=AUTH)
    ).status_code == 409
    assert (await client.get(URL, headers=AUTH)).json() == doc


async def test_private_replication_retry(client, monkeypatch):
    b.restore(sample())
    monkeypatch.setenv("STIG_GITHUB_TOKEN", "mock")
    monkeypatch.setenv("STIG_BACKUP_REPO", "example/backups")
    stored = {}
    private = False

    def github(req):
        if "/contents/" not in req.url.path:
            return httpx.Response(200, json={"private": private})
        if req.method == "PUT":
            assert "sha" not in json.loads(req.content)
            if req.url.path in stored:
                return httpx.Response(422)
            stored[req.url.path] = b.base64.b64decode(json.loads(req.content)["content"])
            return httpx.Response(201)
        return httpx.Response(200, content=stored[req.url.path])

    original = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(github), **kw)
    )
    assert b.replicate() and not stored
    with closing(jobs.connect()) as db, db:
        assert db.execute("SELECT due FROM shooting_backups").fetchone()[0] > 0
        db.execute("UPDATE shooting_backups SET due=0")
    private = True
    assert b.replicate() and not b.replicate()
    assert b.parse(next(iter(stored.values())), b.DAY, b.signing_key()) == sample()
    b.upload("example/backups", "mock", sample(), b.signing_key())
    assert len(stored) == 1


@pytest.mark.skipif(not os.getenv("STIG_PR11_FILE"), reason="requires private PR #11 export")
async def test_original(client, monkeypatch, tmp_path):
    raw = Path(os.environ["STIG_PR11_FILE"]).read_bytes()
    assert b.sha(raw) == b.ORIGINAL
    assert b.sha(b.encode(b.parse(raw, b.DAY, b.signing_key()))) == b.DEC18_DIGEST
    rows = [json.loads(line) for line in raw.splitlines()]
    assert (await client.post(URL, content=raw + b" ", headers=AUTH)).status_code == 400
    for expected in ("restored", "unchanged"):
        result = await client.post(URL, content=raw, headers=AUTH)
        assert result.status_code == 200, result.text
        assert result.json()["status"] == expected
    assert (await client.get("/stig/" + b.DAY)).status_code == 200
    job = (await client.get("/stig/" + b.DAY + "/shooting?details=1")).json()
    assert job["state"] == "completed" and job["done"] == job["total"] == len(job["players"]) == 326
    assert [p["id"] for p in job["players"]] == [p["id"] for p in rows]
    with closing(jobs.connect()) as db:
        assert db.execute("SELECT count(*) FROM shooting_backups").fetchone()[0] == 1
        assert not await jobs.step(db)
    export = await client.get(URL, headers=AUTH)
    assert export.json()["payload"]["players"] == rows
    assert len(export.json()["payload"]["snapshot"]["games"]) == 12
    monkeypatch.setenv("STIG_DB", str(tmp_path / "empty.db"))
    assert (await client.post(URL, content=export.content, headers=AUTH)).json()[
        "status"
    ] == "restored"
    assert (await client.get(URL, headers=AUTH)).content == export.content
    assert [
        p for offset in range(0, 326, 20) for p in jobs.control(b.DAY, "results", offset)["players"]
    ] == rows


async def test_projection_validation(client):
    data = sample()
    p = data["players"][0]
    p.pop("missing")
    data["snapshot"]["games"][0][0]["players"][0]["nba_id"] = "123"
    probs = {str(i) + "+": 0.25 for i in range(1, 8)}
    p.update(
        nba_id="123",
        source="STIG tracking",
        minutes=12,
        makes=1,
        attempts=3,
        probabilities=probs,
        model=dict(mean=1, attempts=3, prob=probs),
    )
    for value in (-1, 0.75, 2):
        probs["5+"] = value
        with pytest.raises(ValueError):
            b.validate(data, b.DAY)
    probs["5+"] = 0.25
    b.validate(data, b.DAY)
    jobs.control(b.DAY, "start")
    assert (
        await client.post(URL, json=b.sign(data, b.signing_key()), headers=AUTH)
    ).status_code == 409
    assert jobs.control(b.DAY)["state"] == "queued"


def remote(monkeypatch, data, failure=None):
    monkeypatch.setenv("STIG_GITHUB_TOKEN", "mock")
    monkeypatch.setenv("STIG_BACKUP_REPO", "example/backups")
    envelope = b.sign(data, b.signing_key())
    digest = envelope["sha256"]
    if failure in ("sha256", "signature"):
        envelope[failure] = "0" * 64
    if failure == "filename":
        digest = "1" * 64
    calls = []

    def github(req):
        calls.append((req.method, req.headers.get("authorization"), req.url.path))
        if failure == "timeout":
            raise httpx.ReadTimeout("simulated")
        if failure == "api":
            return httpx.Response(503)
        if "/contents/" not in req.url.path:
            return httpx.Response(200, json={"private": failure != "public"})
        if req.url.path.endswith("/stig"):
            return httpx.Response(200, json=[dict(type="dir", name=data["day"])])
        if req.url.path.endswith(data["day"]):
            names = [digest]
            if data["day"] == "2026-12-19":
                names.extend(b.EARLIER)
                if failure == "malformed":
                    names.append("unrecognized")
                if failure == "duplicate":
                    names.append(digest)
                if failure == "missing":
                    names.remove(digest)
            if failure == "multiple":
                names.append("0" * 64)
            return httpx.Response(200, json=[dict(type="file", name=d + ".json") for d in names])
        return httpx.Response(200, content=b.encode(envelope))

    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(github), **kw)
    )
    return calls


async def test_cold_recovery(client, monkeypatch):
    snapshot = json.loads(Path(b.__file__).with_name("dec18.json").read_bytes())
    rows = [
        dict(
            id=p["id"],
            team=t["team"],
            player=p["name"],
            status=p["status"],
            nba_id=p.get("nba_id"),
            minutes=None,
            source="Unavailable",
            missing="fixture",
        )
        for t, p, _ in jobs.candidates(snapshot)
    ]
    assert len(rows) == 326
    data = b.completed(b.DAY, snapshot, rows, len(rows))
    monkeypatch.setattr(b, "DEC18_DIGEST", b.sha(b.encode(data)))
    calls = remote(monkeypatch, data, "multiple")
    await b.recover()
    await b.recover()
    assert len(calls) == 6
    assert all(c[:2] == ("GET", "Bearer mock") for c in calls)
    assert (await client.get("/stig/" + b.DAY)).status_code == 200
    assert (await client.get(URL, headers=AUTH)).json()["payload"] == data
    with closing(jobs.connect()) as db:
        assert not db.execute("SELECT 1 FROM shooting_backups").fetchone()
        assert not await jobs.step(db)


@pytest.mark.parametrize(
    "failure", ["signature", "sha256", "filename", "timeout", "api", "public", "credentials"]
)
async def test_failed_recovery(client, monkeypatch, failure):
    from unittest.mock import AsyncMock

    calls = remote(monkeypatch, sample(), failure)
    if failure == "credentials":
        monkeypatch.delenv("STIG_GITHUB_TOKEN")
    worker = AsyncMock()
    monkeypatch.setattr(jobs, "worker", worker)
    await server.background()
    worker.assert_awaited_once()
    assert len(calls) == (
        0 if failure == "credentials" else 1 if failure in ("timeout", "api", "public") else 4
    )
    assert jobs.control(b.DAY)["state"] == "unknown"
    assert (await client.get("/healthz")).text == "ok"


async def test_preserve_existing(client, monkeypatch):
    existing = sample()
    b.restore(existing)
    changed = sample()
    changed["players"][0]["missing"] = "different"
    calls = remote(monkeypatch, changed)
    await b.recover()
    assert len(calls) == 2
    assert (await client.get(URL, headers=AUTH)).json()["payload"] == existing


async def test_health_during_locked_startup(client, monkeypatch):
    from unittest.mock import AsyncMock

    worker = AsyncMock()
    monkeypatch.setattr(jobs, "worker", worker)
    with closing(sqlite3.connect(jobs.path())) as db:
        db.execute("BEGIN EXCLUSIVE")
        start = asyncio.get_running_loop().time()
        task = asyncio.create_task(server.background())
        try:
            await asyncio.sleep(0.05)
            assert (await client.get("/healthz")).status_code == 200
            assert asyncio.get_running_loop().time() - start < 2
            worker.assert_not_awaited()
        finally:
            db.rollback()
            await asyncio.wait_for(task, timeout=2)
    worker.assert_awaited_once()


@pytest.mark.parametrize("failure", [None, "multiple", "signature", "filename", "sha256", "duplicate", "missing", "malformed"])
async def test_dec19_selection(client, monkeypatch, failure):
    day = "2026-12-19"
    data = sample()
    data["day"] = data["snapshot"]["date"] = day
    monkeypatch.setattr(b, "MORNING", b.sha(b.encode(data)))
    calls = remote(monkeypatch, data, failure)
    await b.recover()
    assert all(method == "GET" for method, _, _ in calls)
    assert len(calls) == (4 if failure in (None, "signature", "sha256") else 3)
    if len(calls) == 4:
        assert calls[-1][2].endswith("/" + b.MORNING + ".json")
    assert jobs.control(day)["state"] == ("unknown" if failure else "completed")
    with closing(jobs.connect()) as db:
        assert not db.execute("SELECT 1 FROM shooting_backups").fetchone()
