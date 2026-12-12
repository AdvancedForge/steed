"""Calls and responses in the chatbot relay's protocol, for its tests."""

import json


def response(*calls, exchange="current", **extra):
    return json.dumps(
        {"version": 1, "exchange_id": exchange, "calls": list(calls), **extra}
    )


def call(tool="steed_task_status", arguments=None, identity="one"):
    return {"id": identity, "tool": tool, "arguments": arguments or {}}
