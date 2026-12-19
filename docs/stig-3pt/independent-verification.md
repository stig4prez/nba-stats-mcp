# December 19 independent verification proposal

This draft targets main separately from PR #17. It adds one administrative HTTP route. It does not register an MCP tool, run during startup, schedule work or touch the queue, signed artifacts, projections or SQLite. An explicit release approval and deployment of this draft would be necessary before a real check. Render Free can serve the request within existing service and GitHub quotas. No new instance, shell session, paid job or credential change is needed.

## Security boundary

The route independently parses the original envelope, rejects duplicate JSON keys, canonicalizes the payload, checks SHA-256, the completed day, schema, snapshot date and 115 unique player IDs. It uses cryptography HMAC.verify with SHA-256 over canonical JSON and the existing key's ASCII bytes. It imports no production backup validator, serializer, signer or restore function. The dependency is declared directly and was already in the lock graph.

The route reads only one fixed private GitHub repository, commit, path and digest. The commit is e6b5cb89fb17643dfaf571ab993d4ff843a55f86. The approved payload digest is d35e305749e3284bbf9ec4287356eea41df8adb8eacab92fafa8262c6d8f65d1. A new record requires code review. A GET confirms repository identity and private visibility before a second GET reads the raw envelope. The standard GitHub credential is scoped to requests to the fixed GitHub API origin. Redirects, proxy environment settings and compressed responses are disabled. The content limit is 512 KiB and the overall upstream timeout is 12 seconds. Only the fixed payload can reach the keyed verification step. The operation returns neither a generated MAC nor the stored signature.

The existing STIG_BACKUP_TOKEN authorizes the request. The service rejects missing or overlapping credentials and a mismatched STIG_BACKUP_REPO. Never use STIG_BACKUP_KEY or STIG_GITHUB_TOKEN as a caller credential. The existing administrator has broader powers on other routes, so do not grant this credential to a new operator. The existing GitHub token can also support replication elsewhere. This handler makes only GET requests. One admitted check per 30 seconds per worker limits upstream use. This in-memory limit resets on restart and does not provide distributed rate limiting.

## Procedure after separate approval

1. Review this branch independently of PR #17. Verify the pinned path and commit against the private archive. Require normal deployment authorization for the verifier alone. A deployment can trigger ordinary service cold-start recovery even though the handler has no database access. Confirm the existing signed backups and worker status before authorizing a rollout.
2. From an authorized HTTPS client with existing secure credential injection, send a single empty POST to https://nba-stats-mcp-1.onrender.com/admin/stig/verify-dec19. Supply the existing administrative token as a Bearer credential in the Authorization header only. Do not use a browser address bar, query string, form, shell command history, chat, third-party request tester or verbose request logs. Do not follow redirects. Disable request-body and header capture.
3. Require HTTP 200, verified true, the pinned payload_digest above, record_count 115 and error null. Record only these fields with the reviewed deployment ID and time. On failure the digest and count are null. HTTP 400 indicates unexpected request input, 401 an authentication failure, 429 a cooldown, 502 a private-source failure and 503 missing or invalid configuration. HTTP 422 indicates an invalid envelope, identity, digest or HMAC. Stop on any failure. Never regenerate a signature or relax the pin to obtain a pass.
4. Confirm the existing dashboard and durable worker are unchanged. Retire this narrow route after review through a separately approved change if no further checks are required.

## What a pass establishes

A pass would establish that an independent implementation accepts the pinned record using the original key in Render. It does not establish independent custody, a separate staging environment, an uncompromised runtime or protection from someone controlling both the key and service. If the release requirement mandates a distinct trusted execution environment or authenticated staging restoration, this check alone is insufficient. Keep that gate open until an authorized separate runtime already holding the original key can verify it. The current live service cannot execute this new code without an approved deployment.

## Evidence before deployment

The original file at the pinned commit was checked locally for size, digest, date and unique count only. The original HMAC remains untested by this implementation. All automated HMAC tests use synthetic fixtures. Run python -m pytest with the project and test dependencies installed. The full draft suite had 160 passes and two skips (private historical export and quota-dependent identity test). The combined offline compatibility run with PR #17's shooting modules and tests had 73 passes and one private-fixture skip. No branch merge was performed.
