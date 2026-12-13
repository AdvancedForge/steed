"""Task-bound facade for clients; management/approval stays with the controller."""

import time
from concurrent.futures import Future
from dataclasses import asdict, dataclass, field, is_dataclass

from browser.agents.gateway.command_broker import CommandBroker

CLIENT_COMMANDS = frozenset(
    {
        "task.status",
        "task.capabilities",
        "guide.read",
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


# Page actions that may read the page they lead to in the same call (then):
# one model call instead of two or three (round 13, ai: following one link
# and answering took 9 model calls on Codex, 171k tokens, 53 s).
FOLLOWED_BY_A_LOOK = frozenset(
    {
        "session.open",
        "session.navigate",
        "page.navigate",
        "page.act",
        "page.fill",
        "page.scroll",
    }
)
THEN_KEYS = frozenset({"wait", "find", "role", "detail"})
THEN_WAITS = ("ready", "settled", "changed")
# The gateway answers a call within 30 s: a look afterwards starts only with
# this much of that left, and its wait gets what remains.
THEN_BUDGET_SECONDS = 25
THEN_LEAST_SECONDS = 4


def then_argument(then):
    """then, checked: {wait?, find?, role?, detail?}, or None if it isn't."""
    if not isinstance(then, dict) or not set(then) <= THEN_KEYS:
        return None
    wait, detail = then.get("wait"), then.get("detail", "compact")
    find, role = then.get("find", ""), then.get("role", "")
    if (
        (wait is not None and wait not in THEN_WAITS)
        or detail not in ("compact", "text")
        or not isinstance(find, str)
        or len(find) > 200
        or not isinstance(role, str)
        or len(role) > 32
    ):
        return None
    return {"wait": wait, "detail": detail, "find": find, "role": role}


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
        if command in FOLLOWED_BY_A_LOOK and "then" in arguments:
            then = then_argument(arguments.pop("then"))
            if then is None:
                return self._broker.submit(
                    "client.denied", task_id=self.task_id, reason="invalid_then"
                )
            if command in ("session.navigate", "session.open") and then["wait"] is None:
                then["wait"] = "ready"  # It returns as the page starts loading.
            started = time.monotonic()
            source = self._broker.submit(command, task_id=self.task_id, **arguments)
            return _followed(self, source, arguments.get("session_id"), then, started)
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
    from browser.agents.pages.page_compact import compact_snapshot, text_snapshot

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


def _record(value):
    """An action's result as a plain record, to add the look to."""
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    return dict(value) if isinstance(value, dict) else {"result": value}


def _followed(client, source, session_id, then, started):
    """The action's result, then (once it is done) a look at the page as
    page.inspect gives it, after waiting as asked: both in one answer. Each
    step is its own call, with its own permission. Whatever happens to the
    look, the action's result comes back: the action was done, and must not
    be done again."""
    result = Future()
    record = {}

    def left():
        return THEN_BUDGET_SECONDS - (time.monotonic() - started)

    def finish(page=None, problem=None):
        if result.done():
            return
        if page is not None:
            record["page"] = page
        if problem is not None:
            record["page_not_read"] = (
                f"{problem}: the action was done (do not do it again); "
                "call page.inspect to see the page."
            )
        result.set_result(record)

    def look(_waited=None):
        if left() < 1:
            finish(problem="no_time_left")
            return
        view = {"session_id": session_id, "detail": then["detail"]}
        view.update({k: then[k] for k in ("find", "role") if then[k]})
        try:
            reading = client.submit("page.inspect", **view)
        except Exception as error:
            finish(problem=getattr(error, "code", "inspect_failed"))
            return
        reading.add_done_callback(read)

    def read(future):
        try:
            finish(page=future.result())
        except Exception as error:
            finish(problem=getattr(error, "code", "inspect_failed"))

    def acted(future):
        nonlocal session_id
        try:
            value = future.result()
        except Exception as error:
            result.set_exception(error)
            return
        record.update(_record(value))
        if session_id is None:
            # session.open: the page it opened, from its answer.
            session_id = record.get("session_id")
        if left() < THEN_LEAST_SECONDS:
            finish(problem="no_time_left")
            return
        if then["wait"] is None:
            look()
            return
        timeout = int(min(10, left() - 3) * 1000)
        try:
            waiting = client.submit(
                "page.wait",
                session_id=session_id,
                condition=then["wait"],
                timeout_ms=max(1, timeout),
            )
        except Exception as error:
            finish(problem=getattr(error, "code", "wait_failed"))
            return

        def waited(future):
            try:
                outcome = future.result()
            except Exception as error:
                finish(problem=getattr(error, "code", "wait_failed"))
                return
            status = getattr(outcome, "status", "")
            if status and status != "matched":
                record["waited"] = status
            look()

        waiting.add_done_callback(waited)

    source.add_done_callback(acted)
    return result
