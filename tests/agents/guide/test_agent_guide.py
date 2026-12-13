"""Steed's guide for agents: a short section of best practices for each kind
of work, given to an agent when it is about to do that kind of work, never
in every request (the person asked for every token saving)."""

import unittest

import agent_mcp
from browser import paths
from browser.agents.gateway.agent_tools import TOOLS_BY_NAME
from browser.agents.guide import agent_guide
from browser.agents.providers import agent_provider, codex_provider
from browser.agents.tasks.task_client import CLIENT_COMMANDS


class GuideTests(unittest.TestCase):
    def test_every_topic_has_a_short_section_people_can_read_too(self):
        source = paths.AGENT_GUIDE.read_text(encoding="utf-8")
        self.assertTrue(source.startswith("# Steed's guide for agents"))
        found = agent_guide.sections()
        self.assertEqual(tuple(found), agent_guide.TOPICS)
        for topic, (title, text) in found.items():
            with self.subTest(topic=topic):
                self.assertTrue(title)
                self.assertTrue(text.startswith("- "))
                most = agent_guide.STYLE_MOST if topic == "style" else agent_guide.MOST
                self.assertLessEqual(len(text), most)
                # A point is one line as agents get it: no wrapped lines'
                # indentation to pay for.
                self.assertNotIn("\n  ", text)

    def test_style_comes_first_and_says_to_change_light_and_dark_together(self):
        self.assertEqual(agent_guide.TOPICS[0], "style")
        text = agent_guide.section("style")
        for words in (
            "Change light and dark together",
            ':root[data-theme="light"]',
            ':root[data-theme="dark"]',
            "Change every colour that goes together",
            "4.5:1",
            "notes",
            "Don't override the person's own choices without saying so",
        ):
            self.assertIn(words, text)

    def test_guide_read_gives_one_topic_or_the_list_of_them(self):
        listed = agent_guide.read()
        self.assertEqual(list(listed["topics"]), list(agent_guide.TOPICS))
        self.assertNotIn("guide", listed)
        one = agent_guide.read("tabs")
        self.assertEqual(one["topic"], "tabs")
        self.assertIn("Never take their tab", one["guide"])
        self.assertNotIn("data-theme", one["guide"])
        with self.assertRaises(ValueError):
            agent_guide.read("everything")

    def test_agents_can_read_it_without_asking_for_access(self):
        tool = TOOLS_BY_NAME["steed_guide_read"]
        self.assertEqual(tool.command, "guide.read")
        self.assertIn("guide.read", CLIENT_COMMANDS)
        self.assertIn("guide.read", agent_mcp.READ_ONLY_COMMANDS)
        enum = tool.input_schema["properties"]["topic"]["enum"]
        self.assertEqual(enum, list(agent_guide.TOPICS))
        tool.validate({})
        tool.validate({"topic": "style"})
        with self.assertRaises(ValueError):
            tool.validate({"topic": "all"})
        # Steed's own model follows the same pointers.
        from browser.agents.providers.model_assistant import BROWSING_TOOLS

        self.assertIn("guide.read", BROWSING_TOOLS)

    def test_tools_without_a_discovery_answer_point_to_their_topic(self):
        for name, topic in (
            ("steed_browser_request_control", "tabs"),
            ("steed_library_folders", "files"),
            ("steed_app_list_tools", "connectors"),
            ("steed_signin_request", "private"),
        ):
            with self.subTest(tool=name):
                self.assertIn(
                    f"guide.read topic={topic}", TOOLS_BY_NAME[name].description
                )

    def test_the_style_tools_say_light_and_dark_themselves(self):
        for name in (
            "steed_start_page_capabilities",
            "steed_start_page_propose",
            "steed_settings_propose",
        ):
            with self.subTest(tool=name):
                self.assertIn("light and dark", TOOLS_BY_NAME[name].description)

    def test_no_request_carries_the_guide_itself(self):
        # The instructions every request of a chat carries say nothing of it:
        # it comes with the answer that needs it.
        everywhere = (
            agent_mcp.CHAT_INSTRUCTIONS,
            agent_provider.CHAT_BASICS,
            codex_provider.INSTRUCTIONS,
            agent_mcp.create_server("/nonexistent").instructions,
        )
        for topic in agent_guide.TOPICS:
            first = agent_guide.read(topic)["guide"].splitlines()[0]
            for said in everywhere:
                self.assertNotIn(first[:60], said)


if __name__ == "__main__":
    unittest.main()
