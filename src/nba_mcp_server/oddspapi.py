"""Read-only diagnostic for https://oddspapi.io/docs/get-account."""

import asyncio
import json
import os
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode


def _result(status, quota=None, permissions=None):
    return {"authentication_status": status, "quota": quota, "permissions": permissions}


def _summary(account, key):
    # The response itself contains api_key. Never forward arbitrary fields.
    current = account.get("current_subscription_id")
    subscriptions = account["subscriptions"]
    if not isinstance(subscriptions, list):
        raise ValueError
    if not current and not subscriptions:
        return _result("authenticated")
    plan = next(p for p in subscriptions if current and p["subscription_id"] == current)
    limit, used = plan["request_limit"], plan["request_count"]
    if type(limit) is not int or type(used) is not int or min(limit, used) < 0:
        raise ValueError
    quota = {"limit": limit, "used": used, "remaining": max(0, limit - used)}
    sports = plan["sport_ids"]
    access = plan["websocket_access"]
    if not isinstance(sports, list) or any(type(s) is not int for s in sports):
        raise ValueError
    if type(access) is not int or type(plan["is_active"]) is not bool:
        raise ValueError
    books = {}
    for slug, flags in plan["bookmakers"].items():
        if key in slug or account.get("api_key") == slug:
            raise ValueError
        books[slug] = {name: flags[name] for name in ("has_live_odds", "has_player_props")}
        if any(type(flag) is not bool for flag in books[slug].values()):
            raise ValueError
    return _result(
        "authenticated",
        quota,
        {
            "is_active": plan["is_active"],
            "sport_ids": sports,
            "websocket_access": access,
            "bookmakers": books,
        },
    )


def _check(key):
    # Avoid HTTP client URL logging and redirects since authentication is in the query.
    try:
        with closing(HTTPSConnection("api.oddspapi.io", timeout=10)) as connection:
            connection.set_debuglevel(0)
            connection.request("GET", "/v4/account?" + urlencode({"apiKey": key}))
            response = connection.getresponse()
            if response.status != 200:
                return _result(
                    {
                        401: "unauthorized",
                        403: "forbidden",
                        429: "rate_limited",
                    }.get(response.status, "service_error")
                )
            return _summary(json.loads(response.read()), key)
    except (HTTPException, OSError):
        return _result("connection_error")
    except (ValueError, TypeError, KeyError, AttributeError, StopIteration, RecursionError):
        return _result("invalid_response")


async def check_oddspapi_account() -> dict:
    """Check OddsPapi authentication, remaining quota and current subscription permissions."""
    key = os.getenv("ODDSPAPI_API_KEY", "").strip()
    if not key:
        return _result("missing_key")
    return await asyncio.to_thread(_check, key)
