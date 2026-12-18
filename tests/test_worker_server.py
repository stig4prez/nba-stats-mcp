import asyncio
import os
import socket
import subprocess
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from nba_mcp_server import shooting_jobs as jobs


async def test_http_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("STIG_DB", str(tmp_path / "jobs.db"))
    monkeypatch.delenv("STIG_FACTORS", raising=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    script = """
from unittest.mock import AsyncMock
from nba_mcp_server import shooting_jobs as jobs, server
team = dict(team="OKC", players=[dict(id="1", name="A", games=0, status="Active")],
            scenarios=[dict(rows=[{"MIN": 0}])])
jobs.full_slate.run = AsyncMock(return_value={"games": [[team]]})
jobs.tracking.inputs = AsyncMock(return_value={"logs": {"1": [{}]}})
jobs.tracking.identify = AsyncMock()
server.main()
"""
    day = "2026-12-18"
    with subprocess.Popen(
        [sys.executable, "-c", script, "--transport", "streamable-http", "--port", str(port)],
        env=dict(os.environ, PYTHONPATH=os.path.abspath("src")),
    ) as proc:
        try:
            for _ in range(150):
                assert proc.poll() is None
                with socket.socket() as sock:
                    if sock.connect_ex(("127.0.0.1", port)) == 0:
                        break
                await asyncio.sleep(0.1)
            url = f"http://127.0.0.1:{port}/mcp"
            async with streamable_http_client(url) as (read, write, _):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    result = await client.call_tool("start_stig_3pt_slate", {"day": day})
                    assert not result.isError
                    for _ in range(60):
                        result = await client.call_tool("check_stig_3pt_slate", {"day": day})
                        assert not result.isError
                        if jobs.control(day)["state"] == "completed":
                            break
                        await asyncio.sleep(0.1)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    status = jobs.control(day, "results")
    assert status["worker"]["heartbeat"]
    assert status["state"] == "completed"
    assert status["done"] == status["total"] == 1
    assert status["players"][0]["player"] == "A"
