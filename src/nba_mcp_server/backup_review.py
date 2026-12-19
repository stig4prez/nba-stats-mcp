"""One fixed private record. No signing, storage, restore or MCP tool interface."""

import asyncio
import hashlib
import json
import os
import re
import secrets
import time

import httpx
from cryptography.hazmat.primitives import hashes, hmac
from starlette.responses import JSONResponse

REPO = "stig4prez/stig-slate-backups"
COMMIT = "e6b5cb89fb17643dfaf571ab993d4ff843a55f86"
DAY = "2026-12-19"
DIGEST = "d35e305749e3284bbf9ec4287356eea41df8adb8eacab92fafa8262c6d8f65d1"
COUNT = 115
_next_check = 0.0


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _verify(raw, key):
    envelope = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if set(envelope) != {"payload", "sha256", "signature"}:
        raise ValueError
    payload = envelope["payload"]
    body = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")
    # Pin identity before any keyed operation, even for a compromised upstream.
    if envelope["sha256"] != DIGEST or hashlib.sha256(body).hexdigest() != DIGEST:
        raise ValueError
    players = payload["players"]
    if not (
        payload["schema"] == "stig-3pt/v1"
        and payload["day"] == payload["snapshot"]["date"] == DAY
        and payload["state"] == "completed"
        and isinstance(players, list)
        and payload["done"] == payload["total"] == len(players) == COUNT
        and all(isinstance(p["id"], str) and p["id"].isdecimal() for p in players)
        and len({p["id"] for p in players}) == COUNT
        and re.fullmatch("[0-9a-f]{64}", envelope["signature"])
    ):
        raise ValueError
    # The original key is ASCII hex text, not hex-decoded bytes.
    verifier = hmac.HMAC(key, hashes.SHA256())
    verifier.update(body)
    verifier.verify(bytes.fromhex(envelope["signature"]))


async def _read(client, url, media, limit):
    headers = {"Accept": media, "Accept-Encoding": "identity"}
    async with client.stream("GET", url, headers=headers) as response:
        if (
            response.status_code != 200
            or response.headers.get("content-encoding", "identity") != "identity"
        ):
            raise ValueError
        data = bytearray()
        async for chunk in response.aiter_bytes():
            if len(data) + len(chunk) > limit:
                raise ValueError
            data.extend(chunk)
        return data


async def _download(token):
    base = f"https://api.github.com/repos/{REPO}"
    async with httpx.AsyncClient(
        headers={"Authorization": "Bearer " + token},
        follow_redirects=False,
        trust_env=False,
        timeout=5,
    ) as client:
        info = json.loads(
            await _read(client, base, "application/vnd.github+json", 65536),
            object_pairs_hook=_unique,
        )
        if info["private"] is not True or info["full_name"] != REPO:
            raise ValueError
        url = f"{base}/contents/stig/{DAY}/{DIGEST}.json?ref={COMMIT}"
        return await _read(client, url, "application/vnd.github.raw+json", 512 * 1024)


def _reply(code, error=None):
    passed = code == 200
    return JSONResponse(
        {
            "verified": passed,
            "payload_digest": DIGEST if passed else None,
            "record_count": COUNT if passed else None,
            "error": error,
        },
        status_code=code,
        headers={"Cache-Control": "no-store"},
    )


async def endpoint(request):
    global _next_check
    admin = os.getenv("STIG_BACKUP_TOKEN", "")
    key = os.getenv("STIG_BACKUP_KEY", "")
    token = os.getenv("STIG_GITHUB_TOKEN", "")
    if not (
        re.fullmatch("[0-9a-f]{64}", admin)
        and re.fullmatch("[0-9a-f]{64}", key)
        and token
        and len({key, admin, token}) == 3
        and os.getenv("STIG_BACKUP_REPO") == REPO
    ):
        return _reply(503, "unavailable")
    auth = request.headers.getlist("authorization")
    if len(auth) != 1 or not secrets.compare_digest(auth[0].encode(), b"Bearer " + admin.encode()):
        return _reply(401, "unauthorized")
    if request.scope["query_string"] or request.headers.get("content-length", "0") != "0":
        return _reply(400, "empty_request_required")
    try:
        # Also reject bodies without a declared length. Never parse caller data.
        if await asyncio.wait_for(request.stream().__anext__(), timeout=2):
            return _reply(400, "empty_request_required")
    except Exception:
        return _reply(400, "empty_request_required")
    # One ASGI event loop per worker. No await between admission and reservation.
    if time.monotonic() < _next_check:
        return _reply(429, "retry_later")
    _next_check = time.monotonic() + 30
    try:
        raw = await asyncio.wait_for(_download(token), timeout=12)
    except Exception:
        return _reply(502, "source_unavailable")
    try:
        _verify(raw, key.encode("ascii"))
    except Exception:
        return _reply(422, "verification_failed")
    return _reply(200)
