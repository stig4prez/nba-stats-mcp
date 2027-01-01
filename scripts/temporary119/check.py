"""Single-record Render build check. Never permit this build to reach deployment."""

import hashlib
import hmac
import json
import os
import re
import ssl
import sys
from http.client import HTTPSConnection

SERVICE = "srv-dcfkk229lscs7398e7lg"
REPO = "stig4prez/stig-slate-backups"
REVISION = "2438ae6a15fb76ac2cca800f1573ce15787d6c36"
DAY = "2026-12-19"
DIGEST = "cf652ed8ffdb570192d3632373a176e91292461ffe5addcaea341a7907a5eb0d"
BASE = "/repos/" + REPO
RECORD = f"{BASE}/contents/stig/{DAY}/{DIGEST}.json?ref={REVISION}"
LIMIT = 512 * 1024


def require(condition):
    if not condition:
        raise ValueError()


def unique(items):
    obj = dict(items)
    require(len(items) == len(obj))
    return obj


def read(token, path):
    require(path in (BASE, RECORD))
    # No redirects, cookies, proxies, archive extraction or HTTP debug output.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    client = HTTPSConnection("api.github.com", timeout=10, context=context)
    try:
        client.request(
            "GET",
            path,
            headers={
                "Authorization": "Bearer " + token,
                "User-Agent": "STIG-fixed-preflight",
                "Accept": "application/vnd.github.raw+json"
                if path == RECORD
                else "application/vnd.github+json",
                "Accept-Encoding": "identity",
            },
        )
        response = client.getresponse()
        require(
            response.status == 200
            and response.getheader("Content-Encoding", "identity") == "identity"
        )
        raw = response.read(LIMIT + 1)
        require(len(raw) <= LIMIT)
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    finally:
        client.close()


def verify():
    # Nothing on stdin or the command line selects a record or supplies a key.
    require(os.environ["RENDER_SERVICE_ID"] == SERVICE)
    require(os.environ["STIG_BACKUP_REPO"] == REPO)
    key = os.environ["STIG_BACKUP_KEY"]
    token = os.environ["STIG_GITHUB_TOKEN"]
    require(re.fullmatch("[0-9a-f]{64}", key))
    require(token and not any(c.isspace() for c in token))
    require(key not in token and key != os.environ.get("STIG_BACKUP_TOKEN"))
    require(token != os.environ.get("STIG_BACKUP_TOKEN"))
    repo = read(token, BASE)
    require(repo["private"] is True and repo["full_name"] == REPO)
    envelope = read(token, RECORD)
    require(set(envelope) == {"payload", "sha256", "signature"})
    data = envelope["payload"]
    encoded = json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")
    require(hashlib.sha256(encoded).hexdigest() == envelope["sha256"] == DIGEST)
    require(re.fullmatch("[0-9a-f]{64}", envelope["signature"]))
    # The deployed format uses the original ASCII bytes, not hex-decoded bytes.
    verifier = hmac.new(key.encode("ascii"), digestmod=hashlib.sha256)
    verifier.update(encoded)
    require(hmac.compare_digest(verifier.digest(), bytes.fromhex(envelope["signature"])))
    require(data["day"] == data["snapshot"]["date"] == DAY)
    require(data["schema"] == "stig-3pt/v1" and data["state"] == "completed")
    players = data["players"]
    require(type(players) is list and data["total"] == data["done"] == len(players) == 119)
    ids = [p["id"] for p in players]
    require(all(re.fullmatch("[0-9]+", pid) for pid in ids))
    require(len({int(pid) for pid in ids}) == 119)
    return dict(verified=True, payload_digest=DIGEST, record_count=len(ids), error=None)


def main():
    try:
        require(len(sys.argv) == 1)
        result = verify()
    except Exception:
        result = dict(
            verified=False, payload_digest=None, record_count=None, error="verification failed"
        )
    print(json.dumps(result), flush=True)
    # Deliberate build stop even after successful verification.
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
