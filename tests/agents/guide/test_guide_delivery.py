"""Each discovery answer carries the guide's section for that kind of work,
so an agent has it as it starts, without a request of its own for it."""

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


if __name__ == "__main__":
    unittest.main()
