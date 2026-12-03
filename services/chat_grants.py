"""Each chat's approved grants: one for the person's tabs, one for the rest."""

from collections.abc import MutableMapping

# A chat holds at most one approved grant in each slot, side by side: the
# tabs the person handed it (their signed-in profile) and a private window of
# its own for other sites. Round 12/13: with one grant a chat, an agent
# holding your tab had to give it back to read another site in a private
# window (the "stops using your tab" popup).
TABS = "tabs"
PRIVATE = "private"


def grant_slot(profile):
    """Which of a chat's grants a profile selector fills: "tabs" (the person's
    own signed-in profile: the tabs they hand over and its pages) or
    "private" (private windows, and the chat's files, apps and code)."""
    return PRIVATE if profile == "private" else TABS


class ChatGrants(MutableMapping):
    """Each chat's live grants, task_id -> {slot: (grant_id, LiveGrant)}.

    As a mapping it gives a chat's main grant, (grant_id, LiveGrant): the
    private one when it holds both (its files, apps, code and private windows
    belong to that one), else the one it holds. Setting a grant puts it in its
    own slot, beside the other. Code that works with one page or tab asks for
    the grant of that session or slot instead (TaskServices._authorize)."""

    def __init__(self):
        self._slots = {}

    def __getitem__(self, task_id):
        slots = self._slots[task_id]
        return slots[PRIVATE] if PRIVATE in slots else slots[TABS]

    def __setitem__(self, task_id, value):
        _, grant = value
        self._slots.setdefault(task_id, {})[grant_slot(grant.scope.profile)] = value

    def __delitem__(self, task_id):
        del self._slots[task_id]

    def __iter__(self):
        return iter(list(self._slots))

    def __len__(self):
        return len(self._slots)

    def slot(self, task_id, slot):
        """The chat's grant in one slot, (grant_id, LiveGrant), or None."""
        return self._slots.get(task_id, {}).get(slot)

    def all(self, task_id):
        """Every live grant of a chat, the private one first."""
        slots = self._slots.get(task_id, {})
        return [slots[s] for s in (PRIVATE, TABS) if s in slots]

    def find(self, task_id, grant_id):
        """The chat's live grant with this ID, or None."""
        return next((e for e in self.all(task_id) if e[0] == grant_id), None)

    def remove(self, task_id, grant_id):
        """Forget one live grant of a chat; returns it, or None."""
        slots = self._slots.get(task_id, {})
        for slot, entry in list(slots.items()):
            if entry[0] == grant_id:
                del slots[slot]
                if not slots:
                    del self._slots[task_id]
                return entry
        return None

    def pop_all(self, task_id):
        """Forget every live grant of a chat; returns them."""
        held = self.all(task_id)
        self._slots.pop(task_id, None)
        return held

    def every(self):
        """(task_id, grant_id, LiveGrant) for every chat's every grant."""
        return [
            (task_id, grant_id, grant)
            for task_id in list(self._slots)
            for grant_id, grant in self.all(task_id)
        ]
