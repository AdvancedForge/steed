"""Private transport ownership and failure paths using temporary task services."""

import json
import os
import stat
import time
import unittest
from unittest.mock import patch

from PyQt6.QtNetwork import QLocalSocket

from agents.tasks import test_task_services as fixtures
from browser.agents.chat.conversation_health import connection_state
from browser.agents.gateway.agent_gateway import AgentGateway
from browser.agents.gateway.agent_tools import REQUEST_LIMIT
from browser.agents.tasks.task_store import ACTIVE_STATUSES


class AgentGatewayTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.TaskServiceTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.TaskServiceTests.tearDownClass.__func__)
    wait_for = fixtures.TaskServiceTests.wait_for
    command = fixtures.TaskServiceTests.command

    def setUp(self):
        fixtures.TaskServiceTests.setUp(self)
        self.gateway = AgentGateway(self.service, self.directory.name)
        self.sockets = []
        self.sequence = 0

    def tearDown(self):
        self.gateway.close()
        for socket in self.sockets:
            socket.abort()
        fixtures.TaskServiceTests.tearDown(self)

    def receive(self, socket):
        self.wait_for(lambda: socket.canReadLine())
        return json.loads(bytes(socket.readLine()))

    def connect(self, token=None):
        socket = QLocalSocket()
        self.sockets.append(socket)
        socket.connectToServer(self.gateway.socket_path)
        self.wait_for(
            lambda: socket.state() == QLocalSocket.LocalSocketState.ConnectedState
        )
        socket.write(
            json.dumps({"token": token or self.gateway.token}).encode() + b"\n"
        )
        if token is None:
            self.assertEqual(self.receive(socket), {"connected": True})
        return socket

    def call(self, socket, name, **arguments):
        self.sequence += 1
        socket.write(
            json.dumps(
                {
                    "id": self.sequence,
                    "tool": "steed_" + name.replace(".", "_"),
                    "arguments": arguments,
                }
            ).encode()
            + b"\n"
        )
        response = self.receive(socket)
        self.assertEqual(response["id"], self.sequence)
        return response

    def start(self, socket):
        return self.call(socket, "task.start", objective="Synthetic external task")[
            "result"
        ]["task_id"]

    def bound_connection(self, binding, *, accepted=True):
        socket = QLocalSocket()
        self.sockets.append(socket)
        socket.connectToServer(self.gateway.socket_path)
        self.wait_for(
            lambda: socket.state() == QLocalSocket.LocalSocketState.ConnectedState
        )
        socket.write(
            json.dumps({"token": self.gateway.token, "task_binding": binding}).encode()
            + b"\n"
        )
        if accepted:
            self.assertEqual(self.receive(socket), {"connected": True})
        else:
            self.wait_for(
                lambda: socket.state() == QLocalSocket.LocalSocketState.UnconnectedState
            )
        return socket

    def test_managed_binding_is_single_use_and_cannot_replace_or_impersonate(self):
        task = self.service._create("Trusted chat")
        binding = self.gateway.bind_task(task.task_id)
        socket = self.bound_connection(binding)
        self.assertEqual(
            self.call(socket, "task.status")["result"]["task_id"], task.task_id
        )
        self.assertIn("error", self.call(socket, "task.start", objective="Replacement"))
        self.assertIn(
            "error",
            self.call(socket, "conversation.reply", message_id="forged", text="Forged"),
        )
        self.assertIn("error", self.call(socket, "task.status", task_id="someone-else"))
        self.bound_connection(binding, accepted=False)
        self.assertEqual(len(self.service.store.list_tasks()), 1)
        self.assertEqual(self.service.store.grants(task.task_id), [])

    def chat_connection(self, credential, gateway=None, *, accepted=True):
        gateway = gateway or self.gateway
        socket = QLocalSocket()
        self.sockets.append(socket)
        socket.connectToServer(gateway.socket_path)
        self.wait_for(
            lambda: socket.state() == QLocalSocket.LocalSocketState.ConnectedState
        )
        socket.write(json.dumps({"chat": credential}).encode() + b"\n")
        if accepted:
            self.assertEqual(self.receive(socket), {"connected": True})
        else:
            self.wait_for(
                lambda: socket.state() == QLocalSocket.LocalSocketState.UnconnectedState
            )
        return socket

    def test_each_chat_has_its_own_credential_and_no_shared_token(self):
        self.gateway.close()
        # Steed's own chats only: the run's shared token is not published,
        # so a chat's agent (whose shell can read your files) has nothing to
        # connect outside its chat with.
        self.gateway = AgentGateway(self.service, self.directory.name, outside=False)
        self.assertFalse(self.gateway.discovery.exists())
        first = self.service._create("First chat")
        second = self.service._create("Second chat")
        credential = self.gateway.bind_task(first.task_id)
        other = self.gateway.bind_task(second.task_id)
        socket = self.chat_connection(credential)
        self.assertEqual(
            self.call(socket, "task.status")["result"]["task_id"], first.task_id
        )
        # Limited to its own chat: no other task, no new one.
        self.assertIn("error", self.call(socket, "task.status", task_id=second.task_id))
        self.assertIn("error", self.call(socket, "task.start", objective="Another"))
        # Used once; a copy of it is refused.
        self.chat_connection(credential, accepted=False)
        # The other chat's credential works only for that chat.
        elsewhere = self.chat_connection(other)
        self.assertEqual(
            self.call(elsewhere, "task.status")["result"]["task_id"], second.task_id
        )
        # Ending the chat ends its connection; the other chat goes on.
        self.gateway.end_chat(first.task_id)
        self.wait_for(
            lambda: socket.state() == QLocalSocket.LocalSocketState.UnconnectedState
        )
        self.assertNotIn(first.task_id, self.service.external_tasks)
        self.assertIn(second.task_id, self.service.external_tasks)
        # A chat that ended before its agent connected: its credential too.
        third = self.service._create("Third chat")
        unused = self.gateway.bind_task(third.task_id)
        self.gateway.end_chat(third.task_id)
        self.chat_connection(unused, accepted=False)
        # Letting outside agents in publishes the shared token, privately.
        self.gateway.allow_outside()
        published = json.loads(self.gateway.discovery.read_text())
        self.assertEqual(published["token"], self.gateway.token)
        self.assertEqual(self.gateway.discovery.stat().st_mode & 0o777, 0o600)

    def test_the_adapter_connects_a_chat_with_its_own_credential(self):
        import asyncio
        import threading
        from pathlib import Path

        from agent_mcp import BrowserConnection
        from browser.utils import save_json

        self.gateway.close()
        self.gateway = AgentGateway(self.service, self.directory.name, outside=False)
        task = self.service._create("Adapter chat")
        binding = Path(self.directory.name) / "task-binding.json"
        save_json(
            binding,
            {
                "version": 2,
                "socket": self.gateway.socket_path,
                "chat": self.gateway.bind_task(task.task_id),
            },
        )
        # No agent-access.json to read: the binding file is all it has.
        connection = BrowserConnection(self.gateway.discovery, binding_file=binding)
        answers = []

        def run():
            async def talk():
                await connection.connect()
                answers.append(await connection._call("steed_task_status", {}))
                await connection.close()

            asyncio.run(talk())

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.wait_for(lambda: not thread.is_alive())
        self.assertEqual(answers[0]["result"]["task_id"], task.task_id)

    def test_chats_alone_never_publish_the_shared_token(self):
        from pathlib import Path

        from browser.config import Config
        from browser.profiles.profile_manager import ProfileManager

        with patch.object(Path, "home", return_value=Path(self.directory.name)):
            config = Config()
            manager = ProfileManager(config)
            registry = manager.registry
            seen = []
            registry.agent_access_changed.connect(seen.append)
            discovery = config.config_dir / "agent-access.json"
            try:
                registry.set_agent_access(True, outside=False)
                self.assertIsNotNone(registry.agent_gateway)
                self.assertFalse(registry.outside_agent_access)
                self.assertFalse(discovery.exists())
                # The person turns local agent access on: outside agents too.
                registry.set_agent_access(True)
                self.assertTrue(registry.outside_agent_access)
                self.assertTrue(discovery.exists())
                # A chat starting later leaves it as it is.
                registry.set_agent_access(True, outside=False)
                self.assertTrue(discovery.exists())
                registry.set_agent_access(False)
                self.assertFalse(discovery.exists())
                self.assertEqual(seen, [True, False])
            finally:
                manager.close()

    def test_turning_local_agent_access_off_keeps_the_sidebars_chats(self):
        # Round 18 (ai): turning local agent access off closed the open Codex
        # chat in the sidebar ("Chat closed"), though the setup page says
        # sidebar chats are connected by Steed itself. Outside agents go;
        # the chats stay.
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock

        from browser.config import Config
        from browser.profiles.profile_manager import ProfileManager

        with patch.object(Path, "home", return_value=Path(self.directory.name)):
            config = Config()
            manager = ProfileManager(config)
            registry = manager.registry
            seen = []
            registry.agent_access_changed.connect(seen.append)
            providers = SimpleNamespace(chats={"chat": {}}, close=Mock())
            registry._agent_providers = providers
            try:
                registry.set_agent_access(True)
                gateway = registry.agent_gateway
                registry.set_agent_access(False)
                providers.close.assert_not_called()
                self.assertIs(registry.agent_gateway, gateway)
                self.assertFalse(registry.outside_agent_access)
                self.assertFalse(gateway.discovery.exists())
                # On again: outside agents may connect again.
                registry.set_agent_access(True)
                self.assertTrue(gateway.discovery.exists())
                # No chat going: off closes the private socket, as before.
                providers.chats.clear()
                registry.set_agent_access(False)
                self.assertIsNone(registry.agent_gateway)
                self.assertEqual(seen, [True, False, True, False])
            finally:
                registry._agent_providers = None
                manager.close()

    def test_outside_agents_go_and_chats_stay_when_outside_access_ends(self):
        chat = self.service._create("Sidebar chat")
        chat_socket = self.chat_connection(self.gateway.bind_task(chat.task_id))
        outside = self.connect()
        task_id = self.start(outside)
        token = self.gateway.token
        self.gateway.disallow_outside()
        self.wait_for(
            lambda: outside.state() == QLocalSocket.LocalSocketState.UnconnectedState
        )
        self.assertEqual(self.service.store.get(task_id).status, "cancelled")
        self.assertFalse(self.gateway.outside)
        self.assertFalse(self.gateway.discovery.exists())
        # The token an outside agent read before opens nothing now.
        stale = self.connect(token=token)
        self.wait_for(
            lambda: stale.state() == QLocalSocket.LocalSocketState.UnconnectedState
        )
        # The chat goes on.
        self.assertEqual(
            self.call(chat_socket, "task.status")["result"]["task_id"], chat.task_id
        )
        self.assertIn(chat.task_id, self.service.external_tasks)

    def test_expired_revoked_and_cancelled_bindings_fail_without_new_authority(self):
        for mode in ("expired", "revoked", "cancelled"):
            with self.subTest(mode=mode):
                task = self.service._create("Unconnected chat")
                binding = self.gateway.bind_task(task.task_id)
                if mode == "expired":
                    with patch(
                        "browser.agents.gateway.agent_gateway.time.monotonic",
                        return_value=10**12,
                    ):
                        self.bound_connection(binding, accepted=False)
                elif mode == "revoked":
                    self.gateway.revoke_binding(binding)
                    self.bound_connection(binding, accepted=False)
                else:
                    self.service.cancel_task(task.task_id)
                    self.bound_connection(binding, accepted=False)
                self.assertNotIn(task.task_id, self.service.external_tasks)
                self.assertEqual(self.service.store.grants(task.task_id), [])

    def approved_session(self, socket, task_id):
        grant = self.call(
            socket,
            "grant.request",
            scope={"origins": [self.origin], "allow_private_network": True},
        )["result"]
        self.service.approve_grant(task_id, grant["grant_id"])
        return self.call(socket, "session.open")["result"]["session_id"]

    def test_bound_chat_can_discover_before_requesting_exact_permission(self):
        task = self.service._create("Synthetic resource discovery")
        socket = self.bound_connection(self.gateway.bind_task(task.task_id))
        enabled = self.service.library.create_folder("Synthetic enabled inputs")
        self.service.library.enable(enabled, True)
        self.service.library.create_folder("Synthetic disabled inputs")
        for name in (
            "task.capabilities",
            "browser.context",
            "library.folders",
            "app.list_tools",
        ):
            with self.subTest(name=name):
                result = self.call(socket, name)
                self.assertIn("result", result)
                if name == "library.folders":
                    self.assertEqual([f["id"] for f in result["result"]], [enabled])
        self.assertEqual(self.service.store.grants(task.task_id), [])
        tab_error = self.call(socket, "browser.tabs")["error"]
        self.assertEqual(tab_error["code"], "approval_required")
        self.assertIn("Share browser tabs", tab_error["message"])
        self.assertIn("result", self.call(socket, "library.folders"))
        denied = self.call(socket, "session.open")["error"]
        self.assertEqual(denied["code"], "approval_required")
        self.assertEqual(denied["tool"], "steed_session_open")
        grant = self.call(socket, "grant.request", scope={"actions": ["workspace"]})[
            "result"
        ]
        self.assertEqual(grant["status"], "requested")
        self.service.approve_grant(task.task_id, grant["grant_id"])
        self.assertEqual(
            self.call(socket, "grant.list")["result"][-1]["status"], "approved"
        )

    def test_a_grant_without_a_website_is_refused_before_anyone_is_asked(self):
        # Round 12 (ai): Codex asked for scope {} to "go to Wikipedia"; the
        # popup said "Sites: about:blank only", the person allowed it, and the
        # access opened nothing. Refused with what to send instead, unasked.
        task = self.service._create("Synthetic population question")
        socket = self.bound_connection(self.gateway.bind_task(task.task_id))
        for scope in (
            {},
            {"origins": [], "actions": ["navigate", "inspect", "read"]},
            {"actions": ["computer"]},
            {"actions": ["read"]},  # Reading a page: which one?
            {"actions": ["inspect", "attach"]},
        ):
            with self.subTest(scope=scope):
                error = self.call(socket, "grant.request", scope=scope)["error"]
                self.assertEqual(error["code"], "invalid_scope")
                self.assertEqual(error["field"], "origins")
                self.assertIn("https://en.wikipedia.org", error["message"])
                self.assertIn("Nothing was asked", error["message"])
        self.assertEqual(self.service.store.grants(task.task_id), [])
        # Access that isn't browsing needs no site: an app's results, the
        # task's own files and drafts, a file it saves.
        from browser.agents.tasks.task_policy import browses

        for actions in (
            ["artifact"],
            ["artifact", "read"],
            ["app", "artifact", "read"],
            ["app", "artifact", "workspace"],
            ["workspace", "download"],
        ):
            self.assertFalse(browses(actions), actions)
        files = self.call(socket, "grant.request", scope={"actions": ["artifact"]})
        self.assertEqual(files["result"]["status"], "requested")

    def test_a_missing_action_is_named_with_what_to_ask_for(self):
        # Round 12 (ai): page.inspect needs read; Codex, told only that "this
        # action is missing from the active grant", asked again without it,
        # was refused again and gave up after 970k tokens.
        task = self.service._create("Synthetic population question")
        socket = self.bound_connection(self.gateway.bind_task(task.task_id))
        session = self.approved_session(socket, task.task_id)
        answered = []
        self.service.call_answered.connect(lambda *call: answered.append(call))
        error = self.call(socket, "page.inspect", session_id=session)["error"]
        self.assertEqual(error["code"], "action_out_of_scope")
        # A chat's runaway guard hears of it (AgentProviders).
        self.wait_for(lambda: answered)
        self.assertEqual(
            answered, [(task.task_id, "page.inspect", "action_out_of_scope")]
        )
        self.assertIn("page.inspect needs the read action", error["message"])
        self.assertIn("(it has attach, inspect, navigate)", error["message"])
        self.assertIn("with read added to actions", error["message"])
        # Pressing buttons for the person is not what this was about.
        self.assertNotIn("may_press_buttons", error["message"])

    def test_discovery_rejection_reports_safe_tool_and_schema_guidance(self):
        socket = self.connect()
        task_id = self.start(socket)
        private_value = "SYNTHETIC_PRIVATE_REQUEST_VALUE"
        rejected = self.call(socket, "library.folders", task_id=private_value)
        self.assertEqual(rejected["error"]["code"], "invalid_request")
        self.assertEqual(rejected["error"]["tool"], "steed_library_folders")
        self.assertIn("without task_id", rejected["error"]["message"])
        self.assertNotIn(private_value, json.dumps(rejected))
        event = self.service.store.events(task_id)[-1]
        self.assertEqual(event.payload["command"], "library.folders")
        self.assertEqual(event.payload["stage"], "validation")
        self.assertNotIn(private_value, json.dumps(event.payload))
        self.assertIn("result", self.call(socket, "library.folders"))

    def test_execution_failure_names_the_tool_without_exposing_exception_text(self):
        socket = self.connect()
        task_id = self.start(socket)
        private_value = "SYNTHETIC_PRIVATE_BACKEND_FAILURE"
        with patch.object(
            self.service.backend,
            "capabilities",
            side_effect=RuntimeError(private_value),
        ):
            rejected = self.call(socket, "task.capabilities")
        self.assertEqual(rejected["error"]["tool"], "steed_task_capabilities")
        self.assertEqual(rejected["error"]["code"], "operation_failed")
        event = self.service.store.events(task_id)[-1]
        self.assertEqual(event.kind, "client.rejected")
        self.assertEqual(
            event.payload,
            {
                "command": "task.capabilities",
                "code": "operation_failed",
                "stage": "execution",
            },
        )
        self.assertNotIn(
            private_value, json.dumps(rejected) + json.dumps(event.payload)
        )
        self.assertIn("result", self.call(socket, "task.capabilities"))

    def test_authentication_and_private_discovery(self):
        self.assertEqual(stat.S_IMODE(self.gateway.discovery.stat().st_mode), 0o600)
        self.assertEqual(
            stat.S_IMODE(os.stat(self.gateway.directory.name).st_mode), 0o700
        )
        socket = self.connect("wrong-token")
        self.wait_for(
            lambda: socket.state() == QLocalSocket.LocalSocketState.UnconnectedState
        )
        self.assertEqual(self.service.store.list_tasks(), [])

    def test_conversations_are_bound_to_one_agent_without_site_authority(self):
        first, second = self.connect(), self.connect()
        task, other = self.start(first), self.start(second)
        self.service.send_message(task, "Explicit sidebar prompt")
        result = self.call(first, "conversation.read")["result"]
        self.assertEqual(result["messages"][0]["text"], "Explicit sidebar prompt")
        self.assertEqual(
            self.call(second, "conversation.read")["result"]["messages"], []
        )
        self.assertIn("error", self.call(second, "conversation.read", task_id=task))
        self.assertIn(
            "error",
            self.call(
                first,
                "conversation.reply",
                message_id="reply",
                text="Forged",
                role="user",
            ),
        )
        self.assertIn("error", self.call(first, "conversation.clear"))
        reply = self.call(
            first,
            "conversation.reply",
            message_id="reply",
            text="Part",
            state="streaming",
        )["result"]
        final = self.call(
            first, "conversation.reply", message_id="reply", text="Part two", revision=1
        )["result"]
        self.assertEqual(final["created_sequence"], reply["created_sequence"])
        self.assertEqual(self.service.store.grants(task), [])
        self.assertEqual(self.service.store.grants(other), [])
        self.assertFalse(self.service._sessions)
        self.assertEqual(
            self.call(first, "session.open")["error"]["code"], "approval_required"
        )

    def test_disconnected_task_is_resumed_with_its_token_and_fresh_access(self):
        socket = self.connect()
        started = self.call(socket, "task.start", objective="Synthetic resumable task")
        task = started["result"]["task_id"]
        token = started["result"]["resume_token"]
        self.assertEqual(len(token), 64)
        self.service.send_message(task, "Before the drop")
        grant = self.service._request_grant(
            task, {"origins": ["https://example.org"], "actions": ["navigate"]}
        )
        self.service.approve_grant(task, grant.grant_id)
        socket.abort()
        self.wait_for(lambda: task not in self.service.external_tasks)
        self.assertIn(self.service.store.get(task).status, ACTIVE_STATUSES)
        self.assertNotIn(task, self.service._grants)
        # The sidebar can say how long the task waits for its agent.
        until = self.service.resumable[task]
        self.assertAlmostEqual(until - time.time(), 300, delta=5)
        state = connection_state(
            self.service.store.get(task).status, False, None, until
        )
        self.assertEqual(state["state"], "reconnecting")
        other = self.connect()
        refused = self.call(other, "task.resume", resume_token="0" * 64)
        self.assertIn("error", refused)
        resumed = self.call(other, "task.resume", resume_token=token)["result"]
        self.assertEqual(resumed["task_id"], task)
        self.assertNotEqual(resumed["resume_token"], token)
        self.assertIn(task, self.service.external_tasks)
        self.assertNotIn(task, self.service.resumable)
        texts = [
            m["text"]
            for m in self.call(other, "conversation.read")["result"]["messages"]
        ]
        self.assertEqual(texts, ["Before the drop"])
        # Tokens are single use.
        third = self.connect()
        self.assertIn("error", self.call(third, "task.resume", resume_token=token))

    def test_sessions_released_on_purpose_cancel_instead_of_holding(self):
        socket = self.connect()
        task = self.start(socket)
        socket.write(b'{"release": "cancel"}\n')
        socket.flush()
        self.app.processEvents()
        socket.abort()
        self.wait_for(lambda: self.service.store.get(task).status == "cancelled")
        self.assertNotIn(task, self.gateway.held)
        self.assertNotIn(task, self.service.resumable)

    def test_abandoned_task_stops_waiting_to_reconnect(self):
        socket = self.connect()
        task = self.start(socket)
        socket.abort()
        self.wait_for(lambda: task in self.service.resumable)
        self.gateway._abandon(task)
        self.assertNotIn(task, self.service.resumable)
        self.assertEqual(self.service.store.get(task).status, "cancelled")

    def test_disconnect_retains_interrupted_reply_and_blocks_sending(self):
        patcher = patch("browser.agents.gateway.agent_gateway.RESUME_GRACE_MS", 50)
        patcher.start()
        self.addCleanup(patcher.stop)
        socket = self.connect()
        task = self.start(socket)
        self.call(
            socket,
            "conversation.reply",
            message_id="reply",
            text="Partial",
            state="streaming",
        )
        socket.abort()
        self.wait_for(lambda: task not in self.service.external_tasks)
        # Nobody resumed it within the grace period.
        self.wait_for(lambda: self.service.store.get(task).status == "cancelled")
        self.assertEqual(
            self.service.messages.read(task)["messages"][0]["state"], "interrupted"
        )
        with self.assertRaises(ValueError):
            self.service.send_message(task, "Must not send")

    def test_new_task_on_same_connection_cannot_read_previous_conversation(self):
        socket = self.connect()
        task = self.start(socket)
        self.service.send_message(task, "Private prior conversation")
        self.call(socket, "task.finish")
        other = self.start(socket)
        self.assertNotIn(task, self.service.external_tasks)
        self.assertIn(other, self.service.external_tasks)
        self.assertEqual(
            self.call(socket, "conversation.read")["result"]["messages"], []
        )

    def test_recovery_shares_only_user_selected_material_with_the_requesting_connection(
        self,
    ):
        source = self.service._create("Original private work")
        artifact = self.service.store.store_artifact(
            source.task_id, "Notes", "SYNTHETIC_RETAINED_BODY"
        )
        self.service._finish_task(source.task_id)
        first, second = self.connect(), self.connect()
        task, other = self.start(first), self.start(second)
        result = self.call(first, "task.recover")["result"]
        self.assertEqual(result["status"], "requested")
        self.assertEqual(result["context"], {})
        self.assertIn(
            "error", self.call(second, "task.recover", source_task_id=source.task_id)
        )
        self.service.approve_recovery(
            task, source.task_id, [artifact.artifact_id], evidence=False
        )
        context = self.call(first, "task.recovery")["result"]
        self.assertEqual(context["source_task_id"], source.task_id)
        copied = context["context"]["imported_artifacts"][0]["artifact_id"]
        self.assertIn("error", self.call(first, "artifact.read", artifact_id=copied))
        self.assertEqual(
            self.call(second, "task.recovery")["result"], {"status": "none"}
        )
        self.assertIn("error", self.call(second, "task.recovery", task_id=task))
        self.assertFalse(self.service.store.artifacts(other))
        grant = self.call(first, "grant.request", scope={"actions": ["artifact"]})[
            "result"
        ]
        self.service.approve_grant(task, grant["grant_id"])
        self.assertEqual(
            self.call(first, "artifact.read", artifact_id=copied)["result"]["content"],
            "SYNTHETIC_RETAINED_BODY",
        )

    def test_context_is_bound_to_an_active_task_and_never_opens_a_page(self):
        socket = self.connect()
        self.assertIn("error", self.call(socket, "browser.context"))

        task_id = self.start(socket)
        self.assertEqual(
            self.call(socket, "browser.context")["result"],
            {
                "window_id": None,
                "profile": None,
                "profile_selector": None,
                "shared_profile_available": False,
                "source": "no_browser_window",
                "controlled_tabs": 0,
            },
        )
        self.assertIn("error", self.call(socket, "browser.context", task_id="foreign"))
        self.assertFalse(self.service._sessions)
        self.assertEqual(self.service.store.grants(task_id), [])
        self.call(socket, "task.finish", status="completed")
        self.assertIn("error", self.call(socket, "browser.context"))

    def test_external_watch_returns_metadata_but_never_user_control_authority(self):
        first, second = self.connect(), self.connect()
        task = self.start(first)
        self.start(second)
        session_id = self.approved_session(first, task)
        result = self.call(first, "session.watch", session_id=session_id)["result"]
        self.assertEqual(
            result,
            {"session_id": session_id, "watching": True, "control_owner": "agent"},
        )
        self.assertEqual(
            self.call(second, "session.watch", session_id=session_id)["error"]["code"],
            "session_not_owned",
        )
        for name in ("user.command", "session.take_control", "session.return_control"):
            self.assertIn("error", self.call(first, name))
        self.assertFalse(self.service._controls)

    def test_approval_is_required_and_cannot_be_supplied_by_client(self):
        socket = self.connect()
        task_id = self.start(socket)
        self.assertFalse(
            self.call(socket, "task.capabilities")["result"]["website_scripts"]
        )
        self.assertEqual(
            self.call(socket, "session.open")["error"]["code"], "approval_required"
        )
        self.assertIn("error", self.call(socket, "grant.approve", task_id=task_id))
        events = self.service.store.events(task_id)
        self.assertTrue(
            any(
                event.payload.get("reason") == "external_request_rejected"
                for event in events
            )
        )
        self.assertIn(
            "error", self.call(socket, "grant.request", scope={"actions": ["scripts"]})
        )
        self.assertEqual(self.service._sessions, {})

    def test_task_identity_and_foreign_sessions_are_rejected(self):
        first, second = self.connect(), self.connect()
        first_task, second_task = self.start(first), self.start(second)
        session_id = self.approved_session(second, second_task)
        self.assertIn("error", self.call(first, "task.status", task_id=second_task))
        self.assertEqual(
            self.call(first, "session.inspect", session_id=session_id)["error"]["code"],
            "session_not_owned",
        )
        self.assertIn("error", self.call(first, "task.list"))
        self.assertEqual(
            self.call(first, "task.status")["result"]["task_id"], first_task
        )
        self.assertIn(session_id, self.service._sessions)

    def test_disconnect_cancels_only_owned_task_and_disposes_its_page(self):
        # Disconnected tasks are cancelled once the resume grace period ends.
        patcher = patch("browser.agents.gateway.agent_gateway.RESUME_GRACE_MS", 50)
        patcher.start()
        self.addCleanup(patcher.stop)
        first, second = self.connect(), self.connect()
        first_task, second_task = self.start(first), self.start(second)
        first_session = self.approved_session(first, first_task)
        other_session = self.approved_session(second, second_task)
        first.abort()
        self.wait_for(lambda: self.service.store.get(first_task).status == "cancelled")
        self.assertNotIn(first_session, self.service._sessions)
        self.assertIn(other_session, self.service._sessions)
        self.assertEqual(
            self.call(second, "task.status")["result"]["status"], "running"
        )

    def test_disable_closes_connections_and_removes_discovery(self):
        socket = self.connect()
        task_id = self.start(socket)
        self.approved_session(socket, task_id)
        self.gateway.close()
        self.wait_for(
            lambda: socket.state() == QLocalSocket.LocalSocketState.UnconnectedState
        )
        self.assertFalse(self.gateway.discovery.exists())
        self.assertFalse(self.service._sessions)
        self.assertEqual(self.service.store.get(task_id).status, "cancelled")

    def test_malformed_oversized_and_deep_messages_close_connection(self):
        for raw in (
            b"[]\n",
            b"x" * (REQUEST_LIMIT + 1),
            b"[" * 2000 + b"]" * 2000 + b"\n",
            b'{"id":NaN}\n',
        ):
            with self.subTest(size=len(raw)):
                socket = self.connect()
                socket.write(raw)
                self.wait_for(
                    lambda socket=socket: (
                        socket.state() == QLocalSocket.LocalSocketState.UnconnectedState
                    )
                )
        self.assertEqual(self.service.store.list_tasks(), [])

    def test_disconnect_discards_queued_operation_before_side_effect(self):
        # Disconnected tasks are cancelled once the resume grace period ends.
        patcher = patch("browser.agents.gateway.agent_gateway.RESUME_GRACE_MS", 50)
        patcher.start()
        self.addCleanup(patcher.stop)
        socket = self.connect()
        task_id = self.start(socket)
        self.approved_session(socket, task_id)
        connection = next(iter(self.gateway.connections))
        connection._request({"id": 99, "tool": "steed_task_finish", "arguments": {}})
        connection.close()
        self.app.processEvents()
        # The queued finish never ran; the abandoned task is cancelled instead.
        self.assertNotEqual(self.service.store.get(task_id).status, "completed")
        self.wait_for(lambda: self.service.store.get(task_id).status == "cancelled")

    def test_revocation_denies_further_operations(self):
        socket = self.connect()
        task_id = self.start(socket)
        session_id = self.approved_session(socket, task_id)
        grant_id = self.service.store.grants(task_id)[0].grant_id
        self.service.revoke_grant(task_id, grant_id)
        self.assertEqual(
            self.call(socket, "session.inspect", session_id=session_id)["error"][
                "code"
            ],
            "task_inactive",
        )
        self.assertNotIn(session_id, self.service._sessions)

    def test_operation_timeout_cancels_task_and_closes_connection(self):
        socket = self.connect()
        task_id = self.start(socket)
        self.approved_session(socket, task_id)
        connection = next(iter(self.gateway.connections))
        connection.deadline.timeout.emit()
        self.wait_for(
            lambda: socket.state() == QLocalSocket.LocalSocketState.UnconnectedState
        )
        self.assertEqual(self.service.store.get(task_id).status, "cancelled")
        self.assertFalse(self.service._sessions)

    def test_task_reuse_requires_completion_and_fresh_approval(self):
        socket = self.connect()
        first = self.start(socket)
        first_session = self.approved_session(socket, first)
        self.assertIn(
            "error", self.call(socket, "task.start", objective="Premature replacement")
        )
        self.assertEqual(self.call(socket, "task.status")["result"]["task_id"], first)
        self.call(socket, "task.finish")
        second = self.start(socket)
        self.assertNotEqual(first, second)
        self.assertFalse(self.service.store.grants(second))
        self.assertEqual(
            self.call(socket, "session.open")["error"]["code"], "approval_required"
        )
        self.assertEqual(
            self.call(socket, "session.inspect", session_id=first_session)["error"][
                "code"
            ],
            "session_not_owned",
        )
