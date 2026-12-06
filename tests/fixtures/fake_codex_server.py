"""Synthetic App Server child: exercises actual IPC without models or accounts."""

import json
import os
import socket
import sys
import time

mode = sys.argv[1]
bridge = None
thread = "synthetic-thread"
turn_counter = 0
cwd = None


def emit(value):
    print(json.dumps(value), flush=True)


def event(method, params):
    emit({"method": method, "params": params})


def play(name, request_id, names):
    """A recorded turn (fixtures/recordings/NAME.jsonl), played back: what
    Codex sent (emit), its answer to turn/start (reply), and what Steed must
    send meanwhile (await), answered as recorded."""

    def filled(value):
        if isinstance(value, str):
            return names.get(value, value)
        if isinstance(value, list):
            return [filled(item) for item in value]
        if isinstance(value, dict):
            return {key: filled(item) for key, item in value.items()}
        return value

    path = os.path.join(os.path.dirname(__file__), "recordings", name + ".jsonl")
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            step = json.loads(line)
            if "step" not in step:
                continue
            message = filled(step["message"])
            if step["step"] == "emit":
                emit(message)
            elif step["step"] == "reply":
                emit({"id": request_id, "result": message})
            else:
                asked = json.loads(sys.stdin.readline())
                assert asked["method"] == step["method"], asked
                assert asked["params"] == filled(step["params"]), asked
                emit({"id": asked["id"], "result": message})


for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    method, params = request["method"], request.get("params", {})
    result = {}
    if mode == "startup-hang" and method == "initialize":
        continue
    if method == "initialize":
        result = {"userAgent": "codex_cli_rs/0.160.0"}
    elif method == "account/read":
        result = {"account": None, "requiresOpenaiAuth": mode == "signin"}
        if mode == "plan":
            # Signed in with ChatGPT: who stays with Codex, what plan it is
            # on is all Steed keeps.
            result = {
                "account": {
                    "type": "chatgpt",
                    "email": "someone@example.com",
                    "planType": "plus",
                },
                "requiresOpenaiAuth": True,
            }
    elif method == "config/read":
        result = {"config": {"mcp_servers": {"synthetic-other": {"enabled": True}}}}
    elif method in ("thread/start", "thread/resume"):
        # keep: a saved thread; continue: Steed carrying on a saved thread.
        if mode == "continue":
            assert method == "thread/resume" and "ephemeral" not in params
            thread = params["threadId"]
        else:
            assert method == "thread/start"
            assert isinstance(params["ephemeral"], bool)
            assert params["ephemeral"] is False or mode != "keep"
            if mode == "keep":
                thread = "kept-" + str(time.time_ns())
        cwd = params["cwd"]
        assert "environments" not in params
        assert "runtimeWorkspaceRoots" not in params
        assert "permissions" not in params
        assert "approvalPolicy" not in params
        servers = params["config"]["mcp_servers"]
        assert "synthetic-other" not in servers
        server_name = next(k for k in servers if k.startswith("steed_"))
        assert servers[server_name]["default_tools_approval_mode"] == "approve"
        assert servers[server_name]["tool_timeout_sec"] == 75
        args = servers[server_name]["args"]
        binding_path = args[args.index("--task-binding-file") + 1]
        with open(binding_path) as handle:
            binding = json.load(handle)
        bridge = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        bridge.connect(binding["socket"])
        pipe = bridge.makefile("rwb", buffering=0)
        pipe.write(json.dumps({"chat": binding["chat"]}).encode() + b"\n")
        assert json.loads(pipe.readline()) == {"connected": True}
        result = {
            "thread": {"id": thread},
            "model": "synthetic-runtime-model",
            "modelProvider": "synthetic",
            "approvalPolicy": "never",
            "runtimeWorkspaceRoots": [],
            "activePermissionProfile": {"id": "steed_chat"},
        }
        if mode == "unsafe-profile":
            result["activePermissionProfile"] = {"id": ":danger-full-access"}
        if mode == "model-unreported":
            result.pop("model")
            result.pop("modelProvider")
        elif mode == "model-invalid":
            result["model"] = "<script>synthetic</script>\ninvalid"
    elif method == "mcpServerStatus/list":
        assert params["threadId"] == thread
        assert params["serverName"] == server_name
        result = {
            "data": [
                {"name": server_name},
            ],
            "nextCursor": None,
        }
        if mode == "extra-server":
            result["data"].append({"name": "synthetic-other"})
        if mode == "tools-error":
            result["data"][0]["toolsError"] = "failed to start: No such file"
    elif method == "mcpServer/tool/call":
        pipe.write(
            json.dumps({"id": 1, "tool": "steed_task_status", "arguments": {}}).encode()
            + b"\n"
        )
        response = json.loads(pipe.readline())
        assert "result" in response
        result = {"structuredContent": {"result": response["result"]}, "content": []}
        if mode == "wrong-task":
            result["structuredContent"]["result"]["task_id"] = "not-the-task"
    elif method == "turn/start":
        if mode == "hang":
            continue
        turn_counter += 1
        turn = "turn-" + str(turn_counter)
        assert params["threadId"] == thread
        text = params["input"][0]["text"]
        result = {"turn": {"id": turn}}
        if mode == "disconnect":
            raise SystemExit(0)
        if mode == "malformed":
            print("not-json", flush=True)
            continue
        if mode == "oversized":
            print("x" * (1024 * 1024 + 1), flush=True)
            continue
        if mode == "host-request":
            emit(
                {
                    "id": "host",
                    "method": "item/commandExecution/requestApproval",
                    "params": {"command": "synthetic-private-command"},
                }
            )
            continue
        scope = {"threadId": thread, "turnId": turn}
        if mode == "wrong-thread":
            scope["threadId"] = "other-thread"
        elif mode == "wrong-turn":
            scope["turnId"] = "other-turn"
        answer = "Synthetic reply: " + text
        if mode == "continue":
            answer = f"Resumed {thread} in {cwd}: {text}"
        if mode == "long":
            answer = "🌍" * 2500
        if params.get("model"):  # A model chosen in the chat, for this turn on.
            answer = f"[{params['model']}] {answer}"
        if mode == "recorded" and turn_counter == 1:
            # A turn as Codex sends it, paused mid-reply (Pause All Agents).
            play("codex_paused_turn", request["id"], {"$thread": thread, "$turn": turn})
            continue
        event("turn/started", {"threadId": thread, "turn": {"id": turn}})
        if mode == "model-rerouted-early":
            event(
                "model/rerouted",
                {
                    **scope,
                    "fromModel": "synthetic-runtime-model",
                    "toModel": "synthetic-rerouted-model",
                    "reason": "highRiskCyberActivity",
                },
            )
        if mode == "early-events":
            event(
                "item/agentMessage/delta",
                {**scope, "itemId": "reply", "delta": answer[:8]},
            )
        if mode == "clock":
            emit(
                {
                    "id": "early-clock",
                    "method": "currentTime/read",
                    "params": {"threadId": thread},
                }
            )
            assert (
                type(json.loads(sys.stdin.readline())["result"]["currentTimeAt"]) is int
            )
        emit({"id": request["id"], "result": result})
        if mode == "interruptible" and turn_counter == 1:
            # A long reply under way until Steed interrupts it (Pause All
            # Agents): part of it, then turn/interrupt ends the turn.
            event(
                "item/agentMessage/delta",
                {**scope, "itemId": "reply", "delta": "Partial answer"},
            )
            interrupt = json.loads(sys.stdin.readline())
            assert interrupt["method"] == "turn/interrupt"
            assert interrupt["params"] == scope
            emit({"id": interrupt["id"], "result": {}})
            event(
                "turn/completed",
                {**scope, "turn": {"id": turn, "status": "interrupted"}},
            )
            continue
        if mode in (
            "model-rerouted",
            "model-foreign-reroute",
            "model-invalid-reroute",
        ) or (mode == "model-rerouted-once" and turn_counter == 1):
            event(
                "model/rerouted",
                {
                    **scope,
                    "threadId": "foreign-thread"
                    if mode == "model-foreign-reroute"
                    else thread,
                    "fromModel": "synthetic-runtime-model",
                    "toModel": "<invalid>\nmodel"
                    if mode == "model-invalid-reroute"
                    else "synthetic-rerouted-model",
                    "reason": "highRiskCyberActivity",
                },
            )
        if mode in ("approval", "question", "question-current", "permission"):
            params = {**scope, "itemId": "native-item", "startedAtMs": 1}
            method = "item/commandExecution/requestApproval"
            params["command"] = "synthetic-native-command"
            if mode in ("question", "question-current"):
                method = (
                    "item/tool/requestUserInput"
                    if mode == "question-current"
                    else "tool/requestUserInput"
                )
                params["isBlocking"] = True
                params["questions"] = [
                    {
                        "id": "choice",
                        "header": "Question",
                        "question": "Choose synthetic output",
                        "options": [
                            {"label": "Plain", "description": "Synthetic plain text"}
                        ],
                    }
                ]
            elif mode == "permission":
                method = "item/permissions/requestApproval"
                params["permissions"] = {"network": {"enabled": True}}
                params["cwd"] = "/tmp"
            emit({"id": "native-request", "method": method, "params": params})
            response = json.loads(sys.stdin.readline())
            assert response["id"] == "native-request" and "result" in response
            if mode in ("question", "question-current"):
                assert response["result"]["answers"]["choice"]["answers"] == ["Plain"]
            elif mode == "permission":
                assert response["result"]["permissions"] == {}
            else:
                assert response["result"]["decision"] == "acceptForSession"
        if mode == "child-events":
            child = {"threadId": "synthetic-child", "turnId": "child-turn"}
            event(
                "turn/started",
                {"threadId": child["threadId"], "turn": {"id": child["turnId"]}},
            )
            event(
                "item/started",
                {**child, "item": {"type": "reasoning", "id": "child-item"}},
            )
            event(
                "item/agentMessage/delta",
                {**child, "itemId": "child-item", "delta": "CHILD_PRIVATE"},
            )
            event(
                "item/completed",
                {
                    **child,
                    "item": {
                        "type": "agentMessage",
                        "id": "child-item",
                        "text": "CHILD_PRIVATE",
                    },
                },
            )
            event(
                "turn/completed",
                {
                    "threadId": child["threadId"],
                    "turn": {"id": child["turnId"], "status": "completed"},
                },
            )
        if mode in ("clock", "unsupported-rpc"):
            emit(
                {
                    "id": "optional-request",
                    "method": "currentTime/read"
                    if mode == "clock"
                    else "synthetic/optional",
                    "params": {
                        "threadId": "synthetic-clock-child"
                        if mode == "clock"
                        else thread
                    },
                }
            )
            response = json.loads(sys.stdin.readline())
            assert response["id"] == "optional-request"
            if mode == "clock":
                assert type(response["result"]["currentTimeAt"]) is int
            else:
                assert response["error"]["code"] == -32601
        if mode == "unauthorized":
            # Its sign-in expired: the turn fails, as Codex reports it.
            error = {
                "message": "unexpected status 401 Unauthorized",
                "codexErrorInfo": "unauthorized",
            }
            event("error", {**scope, "error": error, "willRetry": False})
            event(
                "turn/completed",
                {"threadId": thread, "turn": {"id": turn, "status": "failed"}},
            )
            continue
        if mode == "tool-error":
            # Its Steed tool call failed before reaching Steed, then one Steed
            # refused itself (shown by Steed already).
            for tool_id, failure in (
                ("call-1", {"error": {"message": "failed to spawn code-mode host"}}),
                (
                    "call-2",
                    {"result": {"content": [], "isError": True}, "error": None},
                ),
            ):
                event(
                    "item/completed",
                    {
                        **scope,
                        "item": {
                            "type": "mcpToolCall",
                            "id": tool_id,
                            "server": server_name,
                            "tool": "steed_browser_tabs",
                            "status": "failed",
                            "arguments": {},
                            **failure,
                        },
                    },
                )
        if mode in ("notes", "notes-plain"):
            # A note on its way, a call to Steed's tools, then the answer.
            # Codex says each text's phase (commentary, final_answer); with
            # older models it says none (notes-plain).
            note = {
                "type": "agentMessage",
                "id": "note",
                "text": "Need a snapshot. Load page.inspect.",
                "phase": "commentary" if mode == "notes" else None,
            }
            event("item/started", {**scope, "item": {**note, "text": ""}})
            event(
                "item/agentMessage/delta",
                {**scope, "itemId": "note", "delta": note["text"]},
            )
            event("item/completed", {**scope, "item": note})
            call = {
                "type": "mcpToolCall",
                "id": "call",
                "server": "steed",
                "tool": "steed_page_inspect",
                "status": "inProgress",
                "arguments": {},
            }
            if mode == "notes-plain":
                # Without a phase, the tool call says the text was a note.
                event("item/started", {**scope, "item": call})
            event(
                "item/completed",
                {**scope, "item": {**call, "status": "completed", "error": None}},
            )
        if mode == "tool-work":
            event(
                "item/started",
                {**scope, "item": {"type": "commandExecution", "id": "tool"}},
            )
            time.sleep(0.35)
        if mode != "early-events":
            event(
                "item/agentMessage/delta",
                {**scope, "itemId": "reply", "delta": answer[:8]},
            )
        if mode == "slow":
            time.sleep(0.35)
        event(
            "item/agentMessage/delta", {**scope, "itemId": "reply", "delta": answer[8:]}
        )
        reply = {"type": "agentMessage", "id": "reply", "text": answer}
        if mode == "notes":
            reply["phase"] = "final_answer"
        event("item/completed", {**scope, "item": reply})
        # Two model calls in this turn, each reporting its own usage.
        for _ in range(2):
            event(
                "thread/tokenUsage/updated",
                {
                    "threadId": thread,
                    "turnId": turn,
                    "tokenUsage": {
                        "last": {
                            "inputTokens": 50,
                            "cachedInputTokens": 40,
                            "outputTokens": 7,
                        }
                    },
                },
            )
        if mode == "late-usage":
            # Its own web search, outside Steed.
            event(
                "item/completed",
                {
                    **scope,
                    "item": {"type": "webSearch", "id": "ws", "query": "penguin price"},
                },
            )
        event(
            "turn/completed",
            {"threadId": thread, "turn": {"id": turn, "status": "completed"}},
        )
        if mode == "late-usage":
            # The last call's usage, reported after the turn ended.
            event(
                "thread/tokenUsage/updated",
                {
                    "threadId": thread,
                    "turnId": turn,
                    "tokenUsage": {"last": {"inputTokens": 5000, "outputTokens": 20}},
                },
            )
        if mode == "clock":
            emit(
                {
                    "id": "finished-clock",
                    "method": "currentTime/read",
                    "params": {"threadId": thread},
                }
            )
            assert (
                type(json.loads(sys.stdin.readline())["result"]["currentTimeAt"]) is int
            )
        continue
    emit({"id": request["id"], "result": result})
