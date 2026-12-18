import json
from unittest.mock import patch

import pytest

from nba_mcp_server.oddspapi import check_oddspapi_account
from nba_mcp_server.server import mcp

pytestmark = pytest.mark.asyncio
KEY = "test-secret"


@pytest.fixture
def connection(monkeypatch):
    monkeypatch.setenv("ODDSPAPI_API_KEY", KEY)
    with patch("nba_mcp_server.oddspapi.HTTPSConnection") as client:
        yield client.return_value


async def test_missing_key(connection, monkeypatch):
    monkeypatch.delenv("ODDSPAPI_API_KEY")
    tool = next(t for t in await mcp.list_tools() if t.name == "check_oddspapi_account")
    assert tool.annotations.readOnlyHint
    assert not tool.inputSchema["properties"]
    assert (await check_oddspapi_account())["authentication_status"] == "missing_key"
    connection.request.assert_not_called()


async def test_account(connection, caplog):
    permissions = {
        "is_active": True,
        "sport_ids": [10],
        "websocket_access": 0,
        "bookmakers": {"pinnacle+30": {"has_live_odds": False, "has_player_props": True}},
    }
    plan = dict(permissions, subscription_id="current", request_limit=500, request_count=100)
    response = connection.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps(
        {
            "api_key": KEY,
            "current_subscription_id": "current",
            "subscriptions": [{"subscription_id": "old"}, plan],
        }
    )
    result = await check_oddspapi_account()
    connection.request.assert_called_once_with("GET", "/v4/account?apiKey=" + KEY)
    assert result == {
        "authentication_status": "authenticated",
        "quota": {"limit": 500, "used": 100, "remaining": 400},
        "permissions": permissions,
    }
    assert KEY not in caplog.text


@pytest.mark.parametrize(
    "code,status",
    [
        (401, "unauthorized"),
        (403, "forbidden"),
        (429, "rate_limited"),
        (302, "service_error"),
        (500, "service_error"),
        (200, "invalid_response"),
        (None, "connection_error"),
    ],
)
async def test_safe_errors(connection, code, status, caplog):
    if code is None:
        connection.request.side_effect = TimeoutError(KEY)
    response = connection.getresponse.return_value
    response.status = code
    response.read.return_value = KEY
    assert await check_oddspapi_account() == {
        "authentication_status": status,
        "quota": None,
        "permissions": None,
    }
    assert KEY not in caplog.text
