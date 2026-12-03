"""page.fill: several form fields from one page.inspect, in one call.

Filling a 9-field form took 18 tool calls (an act, then a fresh inspect,
for each field: every action ends its snapshot's references), and each call
re-sends the whole conversation: 558k tokens. page.fill takes every field
at once and does the same thing page.act does for each, one after another:
the same permission (edit), the same checks in the page, the same journal.
Between fields it reads the page again itself and finds the next field
where the agent saw it (same frame, same place, same kind and name); if
the page changed so that it can't, it stops there and says so.

It only types into text boxes, chooses options and ticks checkboxes and
radio buttons: never a button, a link or a custom control, and never sends
the form. That stays page.act/page.submit's, with their permissions.
"""

import time
from concurrent.futures import Future

from services.page_inspector import PageInspectionError

MAX_FIELDS = 20
# Leave the gateway's 30 s per call room to answer: past this, the rest of
# the fields are reported unfilled for a second call.
TIME_BUDGET_SECONDS = 20
FILL_KINDS = frozenset({"input", "textarea", "select", "checkbox", "radio", "editable"})
OPERATIONS = {
    "enter": frozenset({"input", "textarea", "editable"}),
    "select": frozenset({"select"}),
    "activate": frozenset({"checkbox", "radio"}),
}
FIELD_KEYS = frozenset({"target_id", "operation", "text", "index"})


def fields_argument(fields):
    """The agent's list, checked: [{target_id, operation, text?, index?}]."""
    if not isinstance(fields, list) or not 1 <= len(fields) <= MAX_FIELDS:
        raise ValueError(f"Give 1 to {MAX_FIELDS} fields")
    checked, seen = [], set()
    for field in fields:
        if not isinstance(field, dict) or not set(field) <= FIELD_KEYS:
            raise ValueError("Each field is {target_id, operation, text or index}")
        target, operation = field.get("target_id"), field.get("operation")
        if not isinstance(target, str) or not 1 <= len(target) <= 128:
            raise ValueError("Invalid target_id")
        if target in seen:
            raise ValueError("Give each field once")
        seen.add(target)
        if operation not in OPERATIONS:
            raise ValueError("Use enter, select or activate (checkboxes and radios)")
        text, index = field.get("text"), field.get("index")
        if operation == "enter" and (not isinstance(text, str) or len(text) > 4096):
            raise ValueError("enter needs text (up to 4096 characters)")
        if operation == "select" and (type(index) is not int or not 0 <= index <= 999):
            raise ValueError("select needs an option index")
        checked.append(
            {
                "target_id": target,
                "operation": operation,
                "text": text if operation == "enter" else None,
                "index": index if operation == "select" else None,
            }
        )
    return checked


def where(snapshot, target_id):
    """(frame index, frame path, target index, descriptor) of a target."""
    for frame_index, frame in enumerate(snapshot.frames):
        for index, target in enumerate(frame.targets):
            if target.target_id == target_id:
                return frame_index, frame.path, index, target
    return None


def _alike(old, new):
    return (old.kind, old.role, old.label) == (new.kind, new.role, new.label)


def refind(snapshot, place):
    """The same field in a fresh snapshot: where it was, or the only one of
    its kind and name in that frame; None when the page changed too much."""
    frame_index, path, index, old = place
    if frame_index >= len(snapshot.frames):
        return None
    frame = snapshot.frames[frame_index]
    if frame.path != path:
        return None
    if index < len(frame.targets) and _alike(old, frame.targets[index]):
        return frame.targets[index]
    alike = [
        target
        for target in frame.targets
        if _alike(old, target) and target.description == old.description
    ]
    return alike[0] if len(alike) == 1 else None


def fill(service, task_id, session_id, snapshot_id, fields):
    """Fill fields one after another; a Future of what each one did."""
    fields = fields_argument(fields)
    snapshot = service.backend.inspector.snapshot(session_id, snapshot_id)
    if snapshot is None:
        raise PageInspectionError("stale_snapshot")
    places = []
    for field in fields:
        place = where(snapshot, field["target_id"])
        if place is None:
            service.backend.inspector.check_stale(session_id, field["target_id"])
            raise PageInspectionError("target_unknown")
        target = place[3]
        if (
            target.kind not in OPERATIONS[field["operation"]]
            or field["operation"] not in target.operations
            or not target.enabled
            or target.read_only
        ):
            raise PageInspectionError("control_unsupported")
        places.append(place)
    actor = service._actor.get()
    started = time.monotonic()
    result = Future()
    done = []

    def finish(stopped=None):
        if result.done():
            return
        result.set_result(
            {
                "session_id": session_id,
                "filled": len(done),
                "fields": done
                + (
                    [{"target_id": fields[len(done)]["target_id"], **stopped}]
                    if stopped is not None
                    else []
                ),
                "not_filled": [f["target_id"] for f in fields[len(done) :]],
                "sent": False,
                "next": "Nothing was sent. page.inspect shows each field's value "
                "(entered_value_kept); the person presses Submit, or you use "
                "page.submit if they asked and you have permission.",
            }
        )

    def as_actor(call):
        token = service._actor.set(actor)
        try:
            return call()
        finally:
            service._actor.reset(token)

    def act(position, snapshot_id, target_id):
        field = fields[position]
        try:
            source = as_actor(
                lambda: service._act(
                    task_id,
                    session_id,
                    snapshot_id,
                    target_id,
                    field["operation"],
                    text=field["text"],
                    index=field["index"],
                )
            )
        except Exception as error:
            finish({"status": "failed", "error": getattr(error, "code", "failed")})
            return
        source.add_done_callback(lambda source: acted(position, source))

    def acted(position, source):
        field = fields[position]
        try:
            value = source.result()
        except Exception as error:
            finish({"status": "failed", "error": getattr(error, "code", "failed")})
            return
        done.append(
            {
                "target_id": field["target_id"],
                "operation": field["operation"],
                "status": value.status,
                **{
                    key: getattr(value, key)
                    for key in ("text_matches", "checked", "selected_index")
                    if getattr(value, key, None) is not None
                },
            }
        )
        if len(done) == len(fields):
            finish()
        elif time.monotonic() - started > TIME_BUDGET_SECONDS:
            finish({"status": "not_tried", "error": "time_limit"})
        else:
            try:
                reading = as_actor(lambda: service._inspect_page(task_id, session_id))
            except Exception as error:
                finish({"status": "failed", "error": getattr(error, "code", "failed")})
                return
            reading.add_done_callback(lambda source: read(position + 1, source))

    def read(position, source):
        try:
            fresh = source.result()
        except Exception as error:
            finish({"status": "failed", "error": getattr(error, "code", "failed")})
            return
        target = refind(fresh, places[position])
        if target is None:
            # The page changed under the agent: it looks again itself.
            finish({"status": "not_tried", "error": "stale_snapshot"})
            return
        act(position, fresh.snapshot_id, target.target_id)

    act(0, snapshot_id, fields[0]["target_id"])
    return result
