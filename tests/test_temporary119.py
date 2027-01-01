"""Synthetic fixtures only. Never authenticate an archive with a fixture key."""

import hashlib
import hmac
import importlib.util
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location(
    "temporary119", Path(__file__).resolve().parents[1] / "scripts/temporary119/check.py"
)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class Preflight(unittest.TestCase):
    def setUp(self):
        self.key = "a" * 64
        self.token = "github-fixture-only"
        self.env = dict(
            RENDER_SERVICE_ID=check.SERVICE,
            STIG_BACKUP_REPO=check.REPO,
            STIG_BACKUP_KEY=self.key,
            STIG_GITHUB_TOKEN=self.token,
            STIG_BACKUP_TOKEN="b" * 64,
        )
        self.repo = {"private": True, "full_name": check.REPO}
        self.data = dict(
            day=check.DAY,
            snapshot=dict(date=check.DAY),
            schema="stig-3pt/v1",
            state="completed",
            done=119,
            total=119,
            players=[dict(id=str(i), name="José") for i in range(1, 120)],
        )
        self.seal()
        self.status = 200
        self.encoding = "identity"
        self.extra = b""

    def seal(self):
        body = json.dumps(self.data, sort_keys=True, separators=(",", ":")).encode()
        self.digest = hashlib.sha256(body).hexdigest()
        self.envelope = dict(
            payload=self.data,
            sha256=self.digest,
            signature=hmac.digest(self.key.encode(), body, "sha256").hex(),
        )

    def run_case(self, success=False, args=()):
        calls = []

        def connection(host, **kwargs):
            client = Mock()

            def request(method, path, headers):
                calls.append((host, method, path, headers))

            def response():
                resp = Mock(status=self.status)
                resp.getheader.return_value = self.encoding
                raw = (
                    json.dumps(self.repo if len(calls) == 1 else self.envelope).encode()
                    + self.extra
                )
                resp.read.side_effect = lambda n: raw[:n]
                return resp

            client.request.side_effect = request
            client.getresponse.side_effect = response
            return client

        output = io.StringIO()
        with (
            patch.dict(os.environ, self.env, clear=True),
            patch.object(sys, "argv", ["check.py", *args]),
            patch.object(check, "DIGEST", self.digest),
            patch.object(check, "HTTPSConnection", connection),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            self.assertEqual(check.main(), 1)
        self.assertEqual(
            json.loads(output.getvalue()),
            dict(
                verified=success,
                payload_digest=self.digest if success else None,
                record_count=119 if success else None,
                error=None if success else "verification failed",
            ),
        )
        for secret in (self.key, self.token, self.envelope["signature"]):
            self.assertNotIn(secret, output.getvalue())
        for i, (host, method, path, headers) in enumerate(calls):
            self.assertEqual(
                (host, method, path), ("api.github.com", "GET", [check.BASE, check.RECORD][i])
            )
            self.assertEqual(headers["Authorization"], "Bearer " + self.token)
            self.assertNotIn(self.key, str(headers))
        return len(calls)

    def test_success_stops_build(self):
        self.assertEqual(self.run_case(True), 2)

    def test_record_is_fixed(self):
        self.assertEqual(
            check.RECORD,
            "/repos/stig4prez/stig-slate-backups/contents/stig/2026-12-19/cf652ed8ffdb570192d3632373a176e91292461ffe5addcaea341a7907a5eb0d.json?ref=2438ae6a15fb76ac2cca800f1573ce15787d6c36",
        )
        self.assertEqual(self.run_case(args=["anything"]), 0)
        with self.assertRaises(ValueError):
            check.read(self.token, "/alternate")

    def test_unbound(self):
        for name in (
            "STIG_BACKUP_KEY",
            "STIG_GITHUB_TOKEN",
            "RENDER_SERVICE_ID",
            "STIG_BACKUP_REPO",
        ):
            with patch.dict(self.env, {name: ""}):
                self.assertEqual(self.run_case(), 0)
        for name in ("STIG_BACKUP_TOKEN", "STIG_GITHUB_TOKEN"):
            with patch.dict(self.env, {name: self.key}):
                self.assertEqual(self.run_case(), 0)

    def test_no_redirects_or_encoded_content(self):
        for self.status in (301, 302, 307, 401, 404, 500):
            self.assertEqual(self.run_case(), 1)
        self.status = 200
        self.encoding = "gzip"
        self.assertEqual(self.run_case(), 1)

    def test_wrong_repository(self):
        for update in [dict(private=False), dict(full_name="another/repo")]:
            with patch.dict(self.repo, update):
                self.assertEqual(self.run_case(), 1)

    def test_invalid_signature_or_digest(self):
        for update in [
            dict(signature="0" * 64),
            dict(signature="junk"),
            dict(sha256="0" * 64),
            dict(extra=1),
        ]:
            with patch.dict(self.envelope, update):
                self.assertEqual(self.run_case(), 2)
        self.data["players"][0]["name"] = "changed"
        self.run_case()

    def test_duplicate_keys_and_oversize(self):
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=check.unique)
        self.extra = b" " * (check.LIMIT + 1)
        self.assertEqual(self.run_case(), 1)

    def test_signed_but_invalid_payload(self):
        for update in [
            dict(done=118),
            dict(state="pending"),
            dict(day="2026-12-18"),
            dict(schema="unknown"),
        ]:
            with patch.dict(self.data, update):
                self.seal()
                self.run_case()
        for pid in ["1", "01", "bad"]:
            self.data["players"][-1]["id"] = pid
            self.seal()
            self.run_case()
        self.data["players"].pop()
        self.seal()
        self.run_case()
