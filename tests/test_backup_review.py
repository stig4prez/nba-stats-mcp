"""Synthetic envelopes only. Never read real credentials or private files."""

import asyncio
import hashlib
import hmac
import json
import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from nba_mcp_server import backup_review as review
from nba_mcp_server import server, shooting_backups, shooting_jobs

URL = "/admin/stig/verify-dec19"


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def fixture_record(key, **changes):
    data = dict(
        schema="stig-3pt/v1",
        day=review.DAY,
        state="completed",
        snapshot={"date": review.DAY},
        done=115,
        total=115,
        players=[{"id": str(i), "name": "fixture-only-ñ"} for i in range(115)],
    )
    data.update(changes)
    return dict(
        payload=data,
        sha256=hashlib.sha256(encode(data)).hexdigest(),
        signature=hmac.digest(key.encode(), encode(data), "sha256").hex(),
    )


@pytest.fixture
async def ctx(monkeypatch, tmp_path):
    key, admin, token = [secrets.token_hex(32) for _ in range(3)]
    db = tmp_path / "untouched.sqlite"
    for k, v in dict(
        STIG_BACKUP_KEY=key,
        STIG_BACKUP_TOKEN=admin,
        STIG_GITHUB_TOKEN=token,
        STIG_BACKUP_REPO=review.REPO,
        STIG_DB=str(db),
    ).items():
        monkeypatch.setenv(k, v)
    envelope = fixture_record(key)
    monkeypatch.setattr(review, "DIGEST", envelope["sha256"])
    monkeypatch.setattr(review, "_next_check", 0)

    def forbidden(*args, **kwargs):
        pytest.fail("Production validator or database accessed")

    for attr in ("parse", "sign", "restore", "validate", "encode", "import_remote"):
        monkeypatch.setattr(shooting_backups, attr, forbidden)
    monkeypatch.setattr(shooting_jobs, "connect", forbidden)
    transport = httpx.ASGITransport(app=server.mcp.streamable_http_app())
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        ctx = SimpleNamespace(
            client=client,
            key=key,
            admin=admin,
            token=token,
            auth={"Authorization": "Bearer " + admin},
            envelope=envelope,
            calls=[],
            mode="ok",
        )

        def github(req):
            ctx.calls.append(req.url)
            assert req.method == "GET" and req.url.host == "api.github.com"
            assert req.headers["authorization"] == "Bearer " + token
            if ctx.mode == "redirect":
                return httpx.Response(302, headers={"location": "https://example.invalid/"})
            if ctx.mode == "timeout":
                raise httpx.ReadTimeout("fixture-only-error")
            if "/contents/" not in req.url.path:
                return httpx.Response(
                    200,
                    json=dict(
                        private=ctx.mode != "public",
                        full_name="wrong/repo" if ctx.mode == "wrong_repo" else review.REPO,
                    ),
                )
            if ctx.mode == "large":
                return httpx.Response(200, content=b"x" * 524289)
            if ctx.mode == "duplicate":
                return httpx.Response(200, content=b'{"payload":{},' + encode(envelope)[1:])
            if ctx.mode == "bad_json":
                return httpx.Response(200, content=b"fixture-only-invalid")
            return httpx.Response(200, content=encode(ctx.envelope))

        real = httpx.AsyncClient

        def new_client(**kw):
            assert kw["follow_redirects"] is False and kw["trust_env"] is False
            return real(transport=httpx.MockTransport(github), **kw)

        monkeypatch.setattr(review.httpx, "AsyncClient", new_client)
        yield ctx
    assert not db.exists()


def sanitized(ctx, response, code):
    assert response.status_code == code
    assert response.headers["cache-control"] == "no-store"
    assert set(response.json()) == {"verified", "payload_digest", "record_count", "error"}
    assert response.json()["verified"] is (code == 200)
    if code != 200:
        assert response.json()["record_count"] is None and response.json()["payload_digest"] is None
    for value in (ctx.key, ctx.token, ctx.admin, ctx.envelope["signature"], "fixture-only"):
        assert value not in response.text


async def test_only_pinned_record(ctx, caplog):
    r = await ctx.client.post(URL, headers=ctx.auth)
    sanitized(ctx, r, 200)
    assert r.json() == dict(
        verified=True, payload_digest=review.DIGEST, record_count=115, error=None
    )
    base = "https://api.github.com/repos/stig4prez/stig-slate-backups"
    assert list(map(str, ctx.calls)) == [
        base,
        f"{base}/contents/stig/2026-12-19/{review.DIGEST}.json?ref={review.COMMIT}",
    ]
    for value in (ctx.key, ctx.token, ctx.admin, ctx.envelope["signature"]):
        assert value not in caplog.text
    sanitized(ctx, await ctx.client.post(URL, headers=ctx.auth), 429)
    assert len(ctx.calls) == 2


async def test_auth_and_request_scope(ctx):
    for headers in ({}, {"Authorization": "Bearer wrong"}, [*ctx.auth.items(), *ctx.auth.items()]):
        sanitized(ctx, await ctx.client.post(URL, headers=headers), 401)
    sanitized(ctx, await ctx.client.post(URL + "?day=2026-12-18", headers=ctx.auth), 400)
    sanitized(ctx, await ctx.client.post(URL, headers=ctx.auth, json={"payload": "x"}), 400)

    async def body():
        yield b"x"

    sanitized(ctx, await ctx.client.post(URL, headers=ctx.auth, content=body()), 400)
    assert (await ctx.client.get(URL, headers=ctx.auth)).status_code == 405
    assert not ctx.calls


@pytest.mark.parametrize(
    "key", ["STIG_BACKUP_KEY", "STIG_BACKUP_TOKEN", "STIG_GITHUB_TOKEN", "STIG_BACKUP_REPO"]
)
async def test_misconfiguration(ctx, monkeypatch, key):
    monkeypatch.setenv(key, ctx.admin)
    if key == "STIG_BACKUP_TOKEN":
        monkeypatch.delenv(key)
    sanitized(ctx, await ctx.client.post(URL, headers=ctx.auth), 503)
    assert not ctx.calls


@pytest.mark.parametrize(
    "mode", ["redirect", "public", "wrong_repo", "large", "timeout", "duplicate", "bad_json"]
)
async def test_source_errors(ctx, mode, caplog):
    ctx.mode = mode
    sanitized(
        ctx,
        await ctx.client.post(URL, headers=ctx.auth),
        422 if mode in ("duplicate", "bad_json") else 502,
    )
    assert "fixture-only-error" not in caplog.text
    if mode in ("public", "wrong_repo", "redirect"):
        assert len(ctx.calls) == 1


@pytest.mark.parametrize(
    "case",
    [
        "bad_mac",
        "wrong_key",
        "forged_digest",
        "other_record",
        "wrong_day",
        "wrong_count",
        "duplicate_id",
        "malformed",
    ],
)
async def test_fail_closed(ctx, case, monkeypatch):
    if case == "bad_mac":
        ctx.envelope["signature"] = "0" * 64
    elif case == "wrong_key":
        monkeypatch.setenv("STIG_BACKUP_KEY", secrets.token_hex(32))
    elif case == "forged_digest":
        ctx.envelope["sha256"] = "1" * 64
    elif case == "malformed":
        ctx.envelope["signature"] = "xx"
    elif case == "other_record":
        ctx.envelope = fixture_record(ctx.key, extra="different signed data")
    else:
        changes = {
            "wrong_day": dict(day="2026-12-18"),
            "wrong_count": dict(done=114),
            "duplicate_id": dict(players=[{"id": "1"}] * 115),
        }[case]
        ctx.envelope = fixture_record(ctx.key, **changes)
        monkeypatch.setattr(review, "DIGEST", ctx.envelope["sha256"])
    sanitized(ctx, await ctx.client.post(URL, headers=ctx.auth), 422)


async def test_concurrent_admission(ctx, monkeypatch):
    fetch = AsyncMock(return_value=encode(ctx.envelope))
    monkeypatch.setattr(review, "_download", fetch)
    results = await asyncio.gather(*(ctx.client.post(URL, headers=ctx.auth) for _ in range(4)))
    assert sorted(r.status_code for r in results) == [200, 429, 429, 429]
    fetch.assert_awaited_once()
