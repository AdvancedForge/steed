"""An agent gateway on a temporary task service, and a client that talks to it."""

import json

from PyQt6.QtNetwork import QLocalSocket

from agents.tasks.task_service_support import TaskServiceFixture
from browser.agents.gateway.agent_gateway import AgentGateway


class AgentGatewayFixture:
    """TaskServiceFixture with the gateway's private socket and a connected
    client."""

    setUpClass = classmethod(TaskServiceFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskServiceFixture.tearDownClass.__func__)
    wait_for = TaskServiceFixture.wait_for
    command = TaskServiceFixture.command

    def setUp(self):
        TaskServiceFixture.setUp(self)
        self.gateway = AgentGateway(self.service, self.directory.name)
        self.sockets = []
        self.sequence = 0

    def tearDown(self):
        self.gateway.close()
        for socket in self.sockets:
            socket.abort()
        TaskServiceFixture.tearDown(self)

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
