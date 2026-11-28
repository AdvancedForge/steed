"""Synthetic ACP agent: JSON-RPC over stdio, without a model or account."""

import json
import os
import socket
import sys

mode = sys.argv[1] if len(sys.argv) > 1 else "normal"
current_model = "fast-1"
session = "sess_fake"
waiting = {}  # our request id -> what to do with the answer
next_id = 100


def send(value):
    print(json.dumps(value), flush=True)


def update(update):
    send(
        {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"sessionId": session, "update": update},
        }
    )


def chunk(text):
    update(
        {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": text},
        }
    )


for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method == "initialize":
        assert message["params"]["protocolVersion"] == 1
        caps = message["params"]["clientCapabilities"]
        assert caps["fs"] == {"readTextFile": False, "writeTextFile": False}
        assert caps["terminal"] is False
        version = 2 if mode == "version" else 1
        send(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "protocolVersion": version,
                    "agentCapabilities": {},
                    "authMethods": [],
                },
            }
        )
    elif method == "session/new":
        params = message["params"]
        assert os.path.isabs(params["cwd"])
        (server,) = params["mcpServers"]
        assert server["name"] == "steed" and "--task-binding-file" in server["args"]
        if mode == "auth":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "error": {"code": -32000, "message": "Authentication required"},
                }
            )
            continue
        # As the MCP server it was given would: connect, bound to the task.
        binding_path = server["args"][server["args"].index("--task-binding-file") + 1]
        with open(binding_path) as handle:
            binding = json.load(handle)
        bridge = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        bridge.connect(binding["socket"])
        pipe = bridge.makefile("rwb", buffering=0)
        pipe.write(
            json.dumps(
                {"token": binding["token"], "task_binding": binding["task_binding"]}
            ).encode()
            + b"\n"
        )
        assert json.loads(pipe.readline()) == {"connected": True}
        result = {"sessionId": session}
        if mode.startswith("models"):
            # The models it can use, and its current one (ACP's session models).
            result["models"] = {
                "availableModels": [
                    {"modelId": "fast-1", "name": "Fast"},
                    {"modelId": "deep-2", "name": "Deep"},
                ],
                "currentModelId": current_model,
            }
        send({"jsonrpc": "2.0", "id": message["id"], "result": result})
    elif method == "session/set_model":
        if mode == "models-hang":
            continue  # Never answers.
        if mode == "models-refuse":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "error": {"code": -32602, "message": "No such model"},
                }
            )
            continue
        current_model = message["params"]["modelId"]
        send({"jsonrpc": "2.0", "id": message["id"], "result": {}})
    elif method == "session/prompt":
        if mode == "prompt-error":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "error": {
                        "code": -32603,
                        "message": "MCP server linear needs authentication; "
                        "it answered 401",
                    },
                }
            )
            continue
        prompt = message["params"]["prompt"]
        text = prompt[-1]["text"]
        first = len(prompt) > 1 and prompt[0]["text"].startswith("[Steed]")
        turn = message["id"]
        if text == "ask":
            # Asks permission; replies after the answer.
            next_id += 1
            waiting[next_id] = turn
            send(
                {
                    "jsonrpc": "2.0",
                    "id": next_id,
                    "method": "session/request_permission",
                    "params": {
                        "sessionId": session,
                        "toolCall": {
                            "toolCallId": "call_1",
                            "title": "Run tests",
                            "kind": "execute",
                            "rawInput": {"command": "pytest"},
                        },
                        "options": [
                            {
                                "optionId": "yes",
                                "name": "Allow once",
                                "kind": "allow_once",
                            },
                            {
                                "optionId": "always",
                                "name": "Always",
                                "kind": "allow_always",
                            },
                            {"optionId": "no", "name": "Reject", "kind": "reject_once"},
                        ],
                    },
                }
            )
            continue
        if text == "files":
            # Asks for something Steed does not offer.
            next_id += 1
            waiting[next_id] = ("files", turn)
            send(
                {
                    "jsonrpc": "2.0",
                    "id": next_id,
                    "method": "fs/read_text_file",
                    "params": {"sessionId": session, "path": "/etc/hostname"},
                }
            )
            continue
        if text == "tools":
            # A call to Steed's tools that failed before reaching Steed, then
            # one Steed refused itself (its JSON answer).
            for call, said in (
                ("t1", "MCP server steed: connection closed"),
                ("t2", '{"error": {"code": "approval_required"}}'),
            ):
                update(
                    {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": call,
                        "title": "steed_browser_tabs (steed MCP Server)",
                        "status": "failed",
                        "content": [
                            {
                                "type": "content",
                                "content": {"type": "text", "text": said},
                            }
                        ],
                    }
                )
        update(
            {
                "sessionUpdate": "agent_thought_chunk",
                "content": {"type": "text", "text": "hmm"},
            }
        )
        chunk("Synthetic ")
        if text == "which model":
            text = f"model {current_model}"
        chunk(f"reply: {text}" + (" (with Steed's note)" if first else ""))
        update(
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "c2",
                "title": "Look",
                "kind": "read",
                "status": "completed",
            }
        )
        chunk("Done.")
        send({"jsonrpc": "2.0", "id": turn, "result": {"stopReason": "end_turn"}})
    elif method == "session/cancel":
        pass
    elif "id" in message and message["id"] in waiting:
        found = waiting.pop(message["id"])
        if isinstance(found, tuple):
            error = message.get("error", {})
            chunk(f"fs refused: {error.get('code')}")
            send(
                {"jsonrpc": "2.0", "id": found[1], "result": {"stopReason": "end_turn"}}
            )
        else:
            outcome = message["result"]["outcome"]
            chunk(f"Permission: {outcome.get('optionId', outcome['outcome'])}")
            send({"jsonrpc": "2.0", "id": found, "result": {"stopReason": "end_turn"}})
