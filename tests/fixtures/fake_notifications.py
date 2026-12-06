"""A stand-in desktop notification service (org.freedesktop.Notifications)
on a test's own D-Bus, as a desktop's would be: it writes each notification
it is asked to show to a file (one JSON line, with the process that sent it)
and then clicks it, closes it or leaves it, as the test says:

    fake_notifications.py ADDRESS RECORD click|close|leave|text-only

text-only is a service without clickable notifications (no "actions")."""

import json
import sys

from jeepney import (
    DBusAddress,
    HeaderFields,
    MessageType,
    new_error,
    new_method_return,
    new_signal,
)
from jeepney.bus_messages import message_bus
from jeepney.io.blocking import open_dbus_connection

PATH = "/org/freedesktop/Notifications"
INTERFACE = "org.freedesktop.Notifications"

address, record, how = sys.argv[1:4]
connection = open_dbus_connection(bus=address)
# Asked who sent each one on a connection of its own, so nothing the
# notifier sends meanwhile is missed on this one.
asking = open_dbus_connection(bus=address)
connection.send_and_get_reply(message_bus.RequestName(INTERFACE))
print("ready", flush=True)
emitter = DBusAddress(PATH, interface=INTERFACE)
count = 0
while True:
    message = connection.receive()
    if message.header.message_type != MessageType.method_call:
        continue
    member = message.header.fields.get(HeaderFields.member)
    if member == "GetCapabilities":
        found = ["body"] if how == "text-only" else ["actions", "body"]
        connection.send(new_method_return(message, "as", (found,)))
    elif member == "GetServerInformation":
        connection.send(
            new_method_return(message, "ssss", ("fake", "steed-tests", "1", "1.2"))
        )
    elif member == "Notify":
        count += 1
        app, _replaces, _icon, summary, body, actions, _hints, expire = message.body
        connection.send(new_method_return(message, "u", (count,)))
        sender = message.header.fields.get(HeaderFields.sender)
        pid = asking.send_and_get_reply(
            message_bus.GetConnectionUnixProcessID(sender)
        ).body[0]
        with open(record, "a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {
                        "id": count,
                        "app": app,
                        "summary": summary,
                        "body": body,
                        "actions": list(actions),
                        "expire": expire,
                        "pid": pid,
                    }
                )
                + "\n"
            )
        if how == "click" and "default" in actions:
            connection.send(
                new_signal(emitter, "ActionInvoked", "us", (count, "default"))
            )
        elif how == "close":
            connection.send(new_signal(emitter, "NotificationClosed", "uu", (count, 2)))
    elif member == "CloseNotification":
        connection.send(new_method_return(message))
    else:
        connection.send(
            new_error(
                message, "org.freedesktop.DBus.Error.UnknownMethod", "s", ("No.",)
            )
        )
