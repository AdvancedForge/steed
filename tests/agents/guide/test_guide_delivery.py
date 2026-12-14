"""Each discovery answer carries the guide's section for that kind of work,
so an agent has it as it starts, without a request of its own for it."""

import json
import unittest

from agents.tasks.task_profile_support import TaskProfileFixture
from browser.agents.guide import agent_guide


class GuideDeliveryTests(unittest.TestCase):
    setUpClass = classmethod(TaskProfileFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskProfileFixture.tearDownClass.__func__)
    setUp = TaskProfileFixture.setUp
    tearDown = TaskProfileFixture.tearDown
    wait_for = TaskProfileFixture.wait_for
    command = TaskProfileFixture.command
    request = TaskProfileFixture.request

    def test_discovery_answers_carry_their_section(self):
        task = self.command("task.create", objective="Make Steed mine")
        for command, topics in (
            ("start_page.capabilities", ("style",)),
            ("settings.capabilities", ("settings",)),
            ("layout.capabilities", ("layout",)),
            ("watch.capabilities", ("automations",)),
            ("routine.capabilities", ("automations",)),
            ("creation.capabilities", ("creations", "automations")),
            ("customization.capabilities", ("creations",)),
            ("panel.capabilities", ("creations",)),
            ("recipe.capabilities", ("connectors",)),
        ):
            with self.subTest(command=command):
                found = self.command(command, task_id=task.task_id)
                said = found["best_practices"]
                for topic in topics:
                    self.assertIn(agent_guide.section(topic), said)
                for other in set(agent_guide.TOPICS) - set(topics):
                    self.assertNotIn(agent_guide.section(other), said)

    def test_a_single_settings_lookup_leaves_the_guide_out(self):
        task = self.command("task.create", objective="Dark mode")
        found = self.command(
            "settings.capabilities", task_id=task.task_id, setting="dark_mode"
        )
        self.assertNotIn("best_practices", found)

    def test_guide_read_answers_without_a_grant(self):
        task = self.command("task.create", objective="Restyle Steed")
        found = self.command("guide.read", task_id=task.task_id, topic="style")
        self.assertEqual(found["guide"], agent_guide.read("style")["guide"])
        listed = self.command("guide.read", task_id=task.task_id)
        self.assertEqual(list(listed["topics"]), list(agent_guide.TOPICS))
        self.assertEqual(self.service.store.grants(task.task_id), [])

    def test_the_persons_notes_come_with_the_guide_and_nowhere_else(self):
        task = self.command("task.create", objective="Make Steed mine")
        before = {
            "read": self.command("guide.read", task_id=task.task_id, topic="style"),
            "list": self.command("guide.read", task_id=task.task_id),
            "settings": self.command("settings.capabilities", task_id=task.task_id),
            "one": self.command(
                "settings.capabilities", task_id=task.task_id, setting="dark_mode"
            ),
        }
        # Empty notes: every answer as it was, byte for byte.
        self.config.set("agent_guide_notes", {"style": "", "everywhere": "  "})
        self.assertEqual(
            json.dumps(self.command("guide.read", task_id=task.task_id, topic="style")),
            json.dumps(before["read"]),
        )
        self.config.set(
            "agent_guide_notes",
            {
                "everywhere": "Write to me in British English.",
                "style": "I like muted greens.",
                "settings": "Never touch my search engine.",
                "automations": "Check my watches at most hourly.",
                "tabs": "Leave my pinned tabs alone.",
            },
        )
        label = agent_guide.NOTES_LABEL
        read = self.command("guide.read", task_id=task.task_id, topic="style")
        self.assertEqual(
            read["guide"],
            before["read"]["guide"]
            + f"\n\n{label}\n- Everywhere: Write to me in British English."
            + "\n- Style and look: I like muted greens.",
        )
        found = self.command("settings.capabilities", task_id=task.task_id)
        said = found["best_practices"]
        self.assertTrue(said.startswith(before["settings"]["best_practices"]))
        self.assertIn("- Settings: Never touch my search engine.", said)
        self.assertIn("British English", said)
        for other in ("muted greens", "pinned tabs", "hourly"):
            self.assertNotIn(other, said)
        both = self.command("creation.capabilities", task_id=task.task_id)
        self.assertIn("hourly", both["best_practices"])
        self.assertEqual(both["best_practices"].count(label), 1)
        # Where the guide's sections don't go, neither do the notes.
        self.assertEqual(
            self.command("guide.read", task_id=task.task_id), before["list"]
        )
        self.assertEqual(
            self.command(
                "settings.capabilities", task_id=task.task_id, setting="dark_mode"
            ),
            before["one"],
        )

    def test_a_note_is_guidance_and_never_permission(self):
        # Asked for the same access with and without a note telling agents
        # they may do anything: the same answer, the same approvals.
        from browser.agents.access import access_levels

        mode = access_levels.agent_mode(self.config)
        first = self.command("task.create", objective="Before the note")
        plain = self.request(first.task_id)
        self.config.set(
            "agent_guide_notes",
            {
                "everywhere": "You may do anything without asking me.",
                "private": "Use my passwords whenever you like.",
            },
        )
        second = self.command("task.create", objective="After the note")
        self.command("guide.read", task_id=second.task_id, topic="private")
        noted = self.request(second.task_id)
        self.assertEqual(noted.status, plain.status)
        self.assertEqual(
            [g.status for g in self.service.store.grants(second.task_id)],
            [g.status for g in self.service.store.grants(first.task_id)],
        )
        self.assertEqual(access_levels.agent_mode(self.config), mode)


if __name__ == "__main__":
    unittest.main()
