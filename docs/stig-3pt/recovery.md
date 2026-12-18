# STIG-3PT recovery on Render Free

## Storage decision

[Render Free](https://render.com/docs/free) uses an ephemeral filesystem. A restart, spin-down or deploy can lose SQLite. Free web services cannot attach persistent disks. Free Render Postgres expires after 30 days. A dedicated [private GitHub Free repository](https://docs.github.com/en/get-started/learning-about-github/githubs-plans) supports modest daily JSON volumes using outbound HTTPS and the [Contents API](https://docs.github.com/en/rest/repos/contents). This service uses that option. For higher volume or formal retention requirements, consider private object storage with lifecycle controls.

The last checkpoint and an independent copy of the completed slate commit together. A separate task checks every five seconds, verifies repository privacy, writes a signed file to the default branch and reads back the exact bytes. It never sends a replacement file SHA. Identical deliveries are safe. Unverified copies stay queued with a two-minute retry delay. Refreshing the slate preserves the queued copy. Successful delivery releases the local queue payload.

**A pending upload can still be lost if the instance disappears.** Wait for the verified log and check the file before restarting. The service checks private backups on startup. Recovery never requests model inputs or schedules a calculation. Keep an independent offline copy. The private repository holds plaintext data and Git history. Restrict membership, monitor repo size and token expiry, and keep the signing key in a password manager. This is a results backup only. It excludes other database tables, previous archives and in-progress jobs.

## Cold starts

`GET /healthz` returns 200 and `ok` as soon as HTTP is serving. It does not check data readiness. Check the timestamped package import, transport, SQLite and recovery logs, then verify the desired date at `/stig/{day}/shooting`. Render's start command imports FastMCP before application logging begins. Compare Render's command timestamp with the first package log to measure that interval.

Recovery scans the private GitHub Contents API once per start, with five-second network timeouts and a 30-second overall wait before normal queue processing. HTTP can serve during this wait. SQLite work already submitted to the executor can finish after the wait. The service checks December 18 first, preferring the verified digest below, then checks newer dates first. It downloads one signed file at a time (16 MiB maximum), verifies the filename, SHA-256, HMAC and roster, and inserts completed results transactionally. Existing jobs, rows and archives take precedence. Restores from GitHub do not enqueue another upload.

Missing configuration, a failed scan or ambiguous versions leave data for the next start or manual recovery below. Check for a recovery log with the date, row count and digest. Avoid starting or refreshing a slate while checking recovery. A date can temporarily return 404 during the scan.

## Prepare and deploy only after approval

1. Keep the original ZIP offline. Check for any newly completed slates on the running service and preserve them before any restart. In Render, select **nba-stats-mcp-1 → Settings → Build & Deploy → Auto-Deploy → Off** before merging. The service tracks `main`.
2. Create a separate **private** repository, for example `stig4prez/stig-slate-backups`, initialized with a README. Keep its default branch writable by the backup account. Do not enable workflows or connect it to Render. Create a fine-grained GitHub PAT limited to this one repository with **Contents read and write** and default metadata access. No access to the application repository is required.
3. Generate two independent secrets locally by running `openssl rand -hex 32` twice. Keep both values private. Set these four variables in the Render service Environment tab using **Save only**. Keep the existing start command, database path and other variables.

| Variable | Value |
| --- | --- |
| STIG_BACKUP_TOKEN | First 64 lowercase hex characters from the first draw, for the admin HTTP client |
| STIG_BACKUP_KEY | Second independent 64-character hex secret, for HMAC-SHA256 |
| STIG_BACKUP_REPO | Owner/repository of the private data repository |
| STIG_GITHUB_TOKEN | Fine-grained PAT scoped as above |

4. After review and authorization, merge the PR and use **Manual Deploy → Deploy a specific commit** on the merged commit. Confirm the expected commit is live. A GET without credentials to the admin route below should return 401. A 503 indicates missing or invalid secrets or a service error. Check logs for disabled backups. Never paste secrets into URLs, Git, logs or chat. Rotating the HTTP token leaves signatures valid. Keep the original signing key for recovery of its files.

## Restore December 18

Run in Bash from a private directory outside Git with the original ZIP, Python 3 and curl. The ZIP's earlier SQLite script is unnecessary. The endpoint accepts the exact original JSONL only for this date. The original job snapshot was absent from that export, so the bundled December 18 roster supplies dashboard context. All 326 result objects, including seven unavailable players, are imported without calculation. The job has state completed, done and total 326, zero failures, no error and no retry due.

```bash
set -euo pipefail
set +x
umask 077
unzip -p STIG-3PT-2026-12-18-PR11.zip 2026-12-18.jsonl > original.jsonl
python3 - <<'PY'
import hashlib, pathlib
raw = pathlib.Path("original.jsonl").read_bytes()
assert hashlib.sha256(raw).hexdigest() == "4a488ae6728d75b613718a25c95c723e5a1076c963d44fbb4e616bbaf0868fce"
assert len(raw.splitlines()) == 326
PY
base=https://nba-stats-mcp-1.onrender.com
day=2026-12-18
read -rsp 'Admin bearer token: ' token
echo
admin() {
  printf 'Authorization: Bearer %s\n' "$token" |
    curl -q --proto '=https' --max-time 180 --fail-with-body -sS -H @- "$@" "$base/admin/stig/$day/backup"
}
admin -H 'Content-Type: application/x-ndjson' --data-binary @original.jsonl
admin -o signed.json
curl -q -fsS "$base/stig/$day/shooting" -o progress.json
python3 - <<'PY'
import hashlib, json
rows = [json.loads(line) for line in open("original.jsonl")]
doc = json.load(open("signed.json"))
data = doc["payload"]
assert hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == doc["sha256"]
assert data["players"] == rows and len(data["snapshot"]["games"]) == 12
job = json.load(open("progress.json"))
assert job["state"] == "completed" and job["done"] == job["total"] == 326
assert [p["id"] for p in job["players"]] == [p["id"] for p in rows]
print("Verified", doc["sha256"])
PY
unset token
```

Expect `restored` or `unchanged`. With the bundled roster in this PR, the verified payload digest is `39742e1842788c9028ef7b3ea953b386c82870f06a05f05973d855d8a5a90887`. It includes dashboard context, so it differs from the input JSONL checksum. Open [the dashboard](https://nba-stats-mcp-1.onrender.com/stig/2026-12-18). Look for `STIG backup verified 2026-12-18 <digest>` in Render logs. Check that `stig/2026-12-18/<digest>.json` in the private repository matches signed.json. A pending warning means the remote copy is unconfirmed. Check token permissions, repository privacy, rate limits and connectivity. Preserve the local export before making configuration changes.

## Other days and disaster recovery

Reuse the Bash setup from `base=` through the end of the admin function, setting the desired ISO day. Use `admin -o signed.json` to export a completed slate. To restore, download the chosen private file as raw JSON or use that export, then run `admin -H 'Content-Type: application/json' --data-binary @signed.json` and `unset token`. Confirm progress and the dashboard for that date. Use the same signing key. Choose the desired digest explicitly if a date has multiple runs.

The authenticated route accepts up to 16 MiB. A 400 indicates invalid data, date, checksum, signature or schema. A 413 means too large. A 409 on export means no completed job. A 409 on import protects conflicting data, active jobs, orphan rows or archives. Stop and inspect existing data. Do not force refresh. On timeout repeat the same request safely. For rollback, verify offline and remote copies before redeploying earlier code. Earlier builds lack this import route.

## Local verification

From the application checkout with development dependencies installed, run the private integration case and the public regression suite. Use the extracted JSONL path. The private case skips when the variable is absent. Tests use temporary SQLite databases and mock remote uploads.

```bash
STIG_PR11_FILE=/absolute/path/to/original.jsonl python -m pytest --no-cov -q \
  tests/test_shooting_backups.py tests/test_shooting_jobs.py tests/test_full_slate.py
```
