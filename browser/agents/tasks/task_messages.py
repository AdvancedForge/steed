"""Bounded task conversations; message bodies stay out of the activity journal."""

import json
import re
from uuid import uuid4

MESSAGE_BYTES = 8192
TASK_BYTES = 1024 * 1024
TASK_MESSAGES = 256
TASK_UPDATES = 2048
MESSAGE_SCHEMA = """
CREATE TABLE IF NOT EXISTS task_messages (
    task_id TEXT NOT NULL REFERENCES tasks(task_id),
    message_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'agent')),
    text TEXT NOT NULL,
    revision INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('streaming', 'complete', 'interrupted', 'cleared')),
    created_sequence INTEGER NOT NULL,
    sequence INTEGER NOT NULL,
    PRIMARY KEY(task_id, message_id)
);
CREATE INDEX IF NOT EXISTS task_messages_cursor ON task_messages(task_id, sequence);
CREATE TABLE IF NOT EXISTS task_conversation_reads (
    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id),
    sequence INTEGER NOT NULL
);
"""


# The line Steed puts before each page it sends along with your message
# (an @-mentioned tab, Ask Agent About This Page, a skill's pages).
PAGE_MARK = re.compile(
    r"^\[(?:Attached tab|This page|Read by the skill's steps): ", re.MULTILINE
)


# The whole line: "[label: title — address]", or a page in Compare with
# Other Tabs ("### 1. title" and its address on the next line).
PAGE_LINE = re.compile(
    r"^\[(?:Attached tab|This page|Read by the skill's steps): .* — (\S*)\]$"
    r"|^### \d+\. .*\n(https?://\S+)$",
    re.MULTILINE,
)


# A page's line and the text sent with it, up to the next thing attached (or
# the message's end).
PAGE_BLOCK = re.compile(
    r"^(\[(?:Attached tab|This page|Read by the skill's steps): [^\n]* — (\S*)\]\n)"
    r"(.*?)"
    r"(?=\n\n\[(?:Attached tab|This page|Read by the skill's steps|From the "
    r"automation|Earlier conversation)[:\]]|\Z)",
    re.MULTILINE | re.DOTALL,
)
# How browser/reading/page_text.trimmed says a page was cut short.
PART_SENT = re.compile(
    r"\(Only part of this page was sent: its first ([\d,]+) of ([\d,]+)"
)
# Shorter than this, a page's text goes again rather than a note about it.
REPEAT_WORTH = 400


def without_repeated_pages(text, sent):
    """A message as its agent gets it: a page whose words this chat's agent
    already had goes as its line and a note saying so, not the same text
    again (a follow-up "@" question on the page you asked about sent all of
    it a second time); a page that goes on from what it had sends the rest.
    sent: {address: text} of the pages this chat sent so far, updated with
    this message's. What you see in the chat is your message as you sent it."""

    def shortened(match):
        line, address, body = match.group(1), match.group(2), match.group(3)
        words, cut, note = body.partition(" … (Only part of this page was sent")
        words = words.rstrip()
        before = sent.get(address, "")
        if len(words) < REPEAT_WORTH or body.startswith("(Steed couldn't read"):
            return match.group(0)
        if before.startswith(words):
            # Every word of it went before.
            said = "(The same text as sent earlier in this chat"
            part = PART_SENT.search(body)
            if part:
                first = part.group(1)
                said += (
                    f": its first {first} of {part.group(2)} characters. To read "
                    f"on, call browser.read_tab with offset {first.replace(',', '')}"
                    " and this page's address as url"
                )
            return (
                line + said + ". If you no longer have it, read it again with "
                "browser.read_tab and this page's address as url.)"
            )
        sent[address] = words
        if len(before) >= REPEAT_WORTH and words.startswith(before):
            # It goes on from what went before: only the rest.
            return (
                line + f"(Its first {len(before):,} characters as sent earlier in this "
                "chat, then:)\n"
                + words[len(before) :].lstrip()
                + (cut + note if cut else "")
            )
        return match.group(0)

    return PAGE_BLOCK.sub(shortened, text) if isinstance(text, str) else text


def attached_pages(text):
    """How many pages a message carries."""
    return len(PAGE_MARK.findall(text)) if isinstance(text, str) else 0


class TaskMessages:
    def __init__(self, store):
        self.store = store

    def read(self, task_id, after=0, limit=16):
        self.store.get(task_id)
        if (
            type(after) is not int
            or after < 0
            or type(limit) is not int
            or not 1 <= limit <= 16
        ):
            raise ValueError("Invalid conversation cursor or limit")
        rows = self.store._db.execute(
            "SELECT * FROM task_messages WHERE task_id=? AND sequence>? "
            "ORDER BY sequence LIMIT ?",
            (task_id, after, limit + 1),
        ).fetchall()
        items = [dict(row) for row in rows[:limit]]
        return {
            "messages": items,
            "cursor": items[-1]["sequence"] if items else after,
            "has_more": len(rows) > limit,
        }

    def post_user(self, task_id, text):
        pages = attached_pages(text)
        return self._post(
            task_id,
            "user",
            "user_" + uuid4().hex,
            text,
            0,
            "complete",
            extra={"pages": pages} if pages else None,
        )

    def acknowledge(self, task_id, page):
        """Record only user messages actually returned to this task's client."""
        self.store.get(task_id)
        sequence = max(
            (
                m["sequence"]
                for m in page["messages"]
                if m["role"] == "user" and m["state"] != "cleared"
            ),
            default=0,
        )
        if sequence <= self.read_sequence(task_id):
            return False
        with self.store._db:
            self.store._db.execute(
                "INSERT INTO task_conversation_reads VALUES (?,?) "
                "ON CONFLICT(task_id) DO UPDATE SET sequence=MAX(sequence,excluded.sequence)",
                (task_id, sequence),
            )
        return True

    def read_sequence(self, task_id):
        self.store.get(task_id)
        row = self.store._db.execute(
            "SELECT sequence FROM task_conversation_reads WHERE task_id=?", (task_id,)
        ).fetchone()
        return row[0] if row else 0

    def openers(self):
        """{task: its first message from the person}, for naming chats."""
        first = {}
        for task_id, text in self.store._db.execute(
            "SELECT task_id, text FROM task_messages "
            "WHERE role='user' AND state!='cleared' ORDER BY created_sequence DESC"
        ):
            first[task_id] = text
        return first

    def mark_progress(self, task_id, message_ids):
        """The agent's messages written on its way to an answer (between its
        tool calls): shown as progress, not as replies."""
        self.store.get(task_id)
        db = self.store._db
        with db:
            for message_id in message_ids:
                row = db.execute(
                    "SELECT role FROM task_messages WHERE task_id=? AND message_id=?",
                    (task_id, message_id),
                ).fetchone()
                if row is None or row["role"] != "agent":
                    raise ValueError("Only the agent's own messages are progress")
                self.store._append(
                    task_id, "conversation.progress", {"message_id": message_id}
                )

    def progress(self, task_id):
        """The IDs of the agent's messages that were progress (mark_progress)."""
        self.store.get(task_id)
        return {
            json.loads(payload).get("message_id")
            for (payload,) in self.store._db.execute(
                "SELECT payload FROM events WHERE task_id=? "
                "AND kind='conversation.progress'",
                (task_id,),
            )
        }

    def sent_pages(self, task_id):
        """The addresses (without a #part) of the pages you sent in this chat."""
        self.store.get(task_id)
        found = set()
        for (text,) in self.store._db.execute(
            "SELECT text FROM task_messages "
            "WHERE task_id=? AND role='user' AND state!='cleared'",
            (task_id,),
        ):
            found.update(
                (marked or listed).split("#", 1)[0]
                for marked, listed in PAGE_LINE.findall(text)
            )
        return found

    def summary(self, task_id):
        """Counts for the trusted UI; never expose file bodies or app results."""
        self.store.get(task_id)
        db = self.store._db
        pending = db.execute(
            "SELECT (SELECT COUNT(*) FROM grants WHERE task_id=? AND status='requested') + "
            "(SELECT COUNT(*) FROM connector_calls WHERE task_id=? AND state='awaiting_review') + "
            "(SELECT COUNT(*) FROM worker_runs WHERE task_id=? AND state='awaiting_approval') + "
            "(SELECT COUNT(*) FROM recipe_proposals WHERE task_id=? AND state='awaiting_approval') + "
            "(SELECT COUNT(*) FROM layout_proposals WHERE task_id=? AND state='awaiting_approval') + "
            "(SELECT COUNT(*) FROM data_panels WHERE task_id=? AND state='awaiting_approval') + "
            "(SELECT COUNT(*) FROM start_page_proposals WHERE task_id=? AND state='awaiting_approval') + "
            "(SELECT COUNT(*) FROM customization_proposals WHERE task_id=? AND state='awaiting_approval') + "
            "(SELECT COUNT(*) FROM watch_proposals WHERE task_id=? AND state='awaiting_approval') + "
            "(SELECT COUNT(*) FROM routine_proposals WHERE task_id=? AND state='awaiting_approval')",
            (task_id,) * 10,
        ).fetchone()[0]
        files, artifacts, receipts = db.execute(
            "SELECT "
            "(SELECT COUNT(*) FROM workspace_files WHERE task_id=?), "
            "(SELECT COUNT(*) FROM artifacts WHERE task_id=?), "
            "(SELECT COUNT(*) FROM connector_calls WHERE task_id=?)",
            (task_id,) * 3,
        ).fetchone()
        return {
            "pending": pending,
            "files": files,
            "artifacts": artifacts,
            "receipts": receipts,
        }

    def post_agent(self, task_id, message_id, text, revision=0, state="complete"):
        if not isinstance(message_id, str) or not re.fullmatch(
            r"[a-zA-Z0-9_-]{1,64}", message_id
        ):
            raise ValueError("Provide a stable message ID")
        return self._post(task_id, "agent", message_id, text, revision, state)

    def _post(
        self,
        task_id,
        role,
        message_id,
        text,
        revision,
        state,
        *,
        audit=None,
        extra=None,
    ):
        task = self.store.get(task_id)
        if task.status not in ("created", "running"):
            raise ValueError("Task is no longer active")
        if (
            not isinstance(text, str)
            or not text.strip()
            or any(ord(c) < 32 and c not in "\n\r\t" for c in text)
            or len(text.encode("utf-8")) > MESSAGE_BYTES
        ):
            raise ValueError("Messages need nonempty text of at most 8 KiB UTF-8")
        if (
            type(revision) is not int
            or not 0 <= revision <= TASK_UPDATES
            or state not in ("streaming", "complete")
        ):
            raise ValueError("Invalid message revision or state")
        db = self.store._db
        row = db.execute(
            "SELECT * FROM task_messages WHERE task_id=? AND message_id=?",
            (task_id, message_id),
        ).fetchone()
        if row:
            if row["role"] != role:
                raise ValueError("Message belongs to another sender")
            if (row["revision"], row["text"], row["state"]) == (revision, text, state):
                return dict(row)
            if (
                row["state"] != "streaming"
                or revision != row["revision"] + 1
                or not text.startswith(row["text"])
            ):
                raise ValueError("Replies must append at the next revision")
        elif revision != 0:
            raise ValueError("New messages start at revision zero")
        count, total = db.execute(
            "SELECT COUNT(*), COALESCE(SUM(length(CAST(text AS BLOB))),0) "
            "FROM task_messages WHERE task_id=?",
            (task_id,),
        ).fetchone()
        updates = db.execute(
            "SELECT COUNT(*) FROM events WHERE task_id=? AND kind='conversation.updated'",
            (task_id,),
        ).fetchone()[0]
        old_bytes = len(row["text"].encode("utf-8")) if row else 0
        if (
            not row
            and count >= TASK_MESSAGES
            or updates >= TASK_UPDATES
            or total - old_bytes + len(text.encode("utf-8")) > TASK_BYTES
        ):
            raise ValueError("Task conversation limit reached")
        with db:
            self.store._append(
                task_id,
                "conversation.updated",
                {
                    "message_id": message_id,
                    "role": role,
                    "revision": revision,
                    "state": state,
                    # How many pages went along (a count, never their text).
                    **(extra or {}),
                },
            )
            sequence = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            db.execute(
                "INSERT INTO task_messages VALUES (?,?,?,?,?,?,?,?) "
                "ON CONFLICT(task_id,message_id) DO UPDATE SET text=excluded.text, "
                "revision=excluded.revision, state=excluded.state, sequence=excluded.sequence",
                (
                    task_id,
                    message_id,
                    role,
                    text,
                    revision,
                    state,
                    row["created_sequence"] if row else sequence,
                    sequence,
                ),
            )
            if audit is not None:
                # Trusted UI receipts commit with the message, never before delivery.
                audit()
        return dict(
            db.execute(
                "SELECT * FROM task_messages WHERE task_id=? AND message_id=?",
                (task_id, message_id),
            ).fetchone()
        )

    def end(self, task_id):
        """Keep unfinished reply text but mark it interrupted on task shutdown."""
        self.store.get(task_id)
        db = self.store._db
        for row in db.execute(
            "SELECT message_id FROM task_messages WHERE task_id=? AND state='streaming'",
            (task_id,),
        ).fetchall():
            self.store._append(
                task_id, "conversation.interrupted", {"message_id": row[0]}
            )
            sequence = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            db.execute(
                "UPDATE task_messages SET state='interrupted', sequence=? WHERE task_id=? AND message_id=?",
                (sequence, task_id, row[0]),
            )

    def clear(self, task_id):
        """Retain tombstones so cleared message IDs cannot be replayed."""
        self.store.get(task_id)
        db = self.store._db
        with db:
            for row in db.execute(
                "SELECT message_id FROM task_messages WHERE task_id=? AND state!='cleared'",
                (task_id,),
            ).fetchall():
                self.store._append(
                    task_id, "conversation.cleared", {"message_id": row[0]}
                )
                sequence = db.execute("SELECT last_insert_rowid()").fetchone()[0]
                db.execute(
                    "UPDATE task_messages SET text='', state='cleared', sequence=? WHERE task_id=? AND message_id=?",
                    (sequence, task_id, row[0]),
                )
