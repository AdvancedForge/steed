"""Task-bound facade for clients; management/approval stays with the controller."""

from concurrent.futures import Future
from dataclasses import dataclass, field

from services.command_broker import CommandBroker

CLIENT_COMMANDS = frozenset(
    {
        "task.status",
        "task.capabilities",
        "browser.context",
        "start_page.capabilities",
        "start_page.propose",
        "start_page.status",
        "customization.capabilities",
        "customization.propose",
        "customization.status",
        "watch.capabilities",
        "watch.propose",
        "watch.status",
        "routine.capabilities",
        "routine.propose",
        "routine.status",
        "reading.search",
        "reading.status",
        "browser.read_tab",
        "browser.read_tab_status",
        "settings.capabilities",
        "settings.propose",
        "creation.capabilities",
        "custom_page.propose",
        "automation.propose",
        "creation.status",
        "settings.status",
        "signin.request",
        "signin.status",
        "browser.ask_person",
        "browser.ask_person_status",
        "customizations.list",
        "customizations.read",
        "customizations.change",
        "customizations.status",
        "panel.capabilities",
        "panel.propose",
        "panel.status",
        "panel.publish",
        "layout.capabilities",
        "layout.propose",
        "layout.status",
        "browser.tabs",
        "browser.request_control",
        "browser.control_status",
        "session.adopt",
        "task.events",
        "conversation.read",
        "conversation.reply",
        "conversation.wait",
        "task.finish",
        "task.recover",
        "task.recovery",
        "artifact.store",
        "artifact.list",
        "artifact.read",
        "workspace.begin",
        "workspace.write",
        "workspace.seal",
        "workspace.list",
        "workspace.read",
        "workspace.export",
        "workspace.stage_extension",
        "library.folders",
        "library.list",
        "library.search",
        "library.read",
        "library.mkdir",
        "library.write_begin",
        "library.write_chunk",
        "library.write_commit",
        "library.remove",
        "library.restore",
        "library.import_workspace",
        "library.save_workspace",
        "worker.run",
        "worker.capabilities",
        "worker.status",
        "worker.list",
        "worker.cancel",
        "recipe.propose",
        "recipe.validate",
        "recipe.status",
        "recipe.list",
        "recipe.capabilities",
        "app.list_tools",
        "app.call_tool",
        "app.status",
        "app.cancel",
        "app.reconcile",
        "app.reconcile_history",
        "grant.request",
        "grant.list",
        "session.open",
        "session.navigate",
        "session.inspect",
        "page.inspect",
        "page.tools",
        "page.call_tool",
        "page.capture",
        "page.click",
        "page.type",
        "page.key",
        "page.target",
        "page.navigate",
        "page.act",
        "page.fill",
        "page.submit",
        "page.scroll",
        "page.wait",
        "page.download",
        "page.upload",
        "download.status",
        "download.cancel",
        "session.attach",
        "session.watch",
        "session.stop",
        "session.close",
    }
)


@dataclass(frozen=True)
class TaskClient:
    """A dispatcher handle, not a sandbox for arbitrary in-process Python."""

    task_id: str
    _broker: CommandBroker = field(repr=False)

    def submit(self, command, **arguments) -> Future:
        if not isinstance(command, str) or command not in CLIENT_COMMANDS:
            return self._broker.submit(
                "client.denied",
                task_id=self.task_id,
                reason="client_command_unavailable",
            )
        provided = arguments.pop("task_id", self.task_id)
        if provided != self.task_id:
            return self._broker.submit(
                "client.denied", task_id=self.task_id, reason="task_identity_mismatch"
            )
        if command == "page.inspect":
            # Agents read pages compactly unless they ask for every field: a
            # long page in parts, or what matches the words they look for.
            detail = arguments.pop("detail", "compact")
            view = {
                "find": arguments.pop("find", ""),
                "role": arguments.pop("role", ""),
                "text_offset": arguments.pop("text_offset", 0),
                "target_offset": arguments.pop("target_offset", 0),
            }
            if (
                detail not in ("compact", "full", "text")
                or not isinstance(view["find"], str)
                or len(view["find"]) > 200
                or not isinstance(view["role"], str)
                or len(view["role"]) > 32
                or any(
                    type(view[key]) is not int or not 0 <= view[key] <= 2_000_000
                    for key in ("text_offset", "target_offset")
                )
            ):
                return self._broker.submit(
                    "client.denied", task_id=self.task_id, reason="invalid_detail"
                )
            if detail == "full":
                return self._broker.submit(command, task_id=self.task_id, **arguments)
            wide = any(view.values())
            source = self._broker.submit(
                command, task_id=self.task_id, wide=bool(wide), **arguments
            )
            return _compacted(source, view, text_only=detail == "text")
        return self._broker.submit(command, task_id=self.task_id, **arguments)


def _compacted(source, view, *, text_only=False):
    from services.page_compact import compact_snapshot, text_snapshot

    result = Future()

    def done(future):
        try:
            if text_only:
                result.set_result(
                    text_snapshot(
                        future.result(),
                        find=view["find"],
                        text_offset=view["text_offset"],
                    )
                )
                return
            result.set_result(compact_snapshot(future.result(), **view))
        except Exception as error:
            result.set_exception(error)

    source.add_done_callback(done)
    return result
