"""A stand-in agent for quick jobs that prints what Claude Code's stream-json
or Codex's --json prints: its answer and what it used."""

import json
import sys

kind = sys.argv[1]
answer = sys.argv[2] if len(sys.argv) > 2 else "NOTIFY: The price dropped."
sys.stdin.read()
if kind == "claude":
    lines = [
        {"type": "system", "subtype": "init", "apiKeySource": "none"},
        {
            "type": "result",
            "subtype": "success",
            "result": answer,
            "usage": {
                "input_tokens": 3,
                "cache_creation_input_tokens": 3000,
                "cache_read_input_tokens": 1000,
                "output_tokens": 40,
            },
            "total_cost_usd": 0.0123,
        },
    ]
else:
    lines = [
        {"type": "thread.started", "thread_id": "synthetic"},
        {
            "type": "item.completed",
            "item": {"id": "i", "type": "agent_message", "text": answer},
        },
        {
            "type": "turn.completed",
            "usage": {
                "input_tokens": 14000,
                "cached_input_tokens": 12000,
                "output_tokens": 9,
            },
        },
    ]
for line in lines:
    print(json.dumps(line))
