"""What Steed adds to every request its agents make, measured: their
instructions and the Steed connection's guide stay short (round 8's review:
one page question cost 177k tokens, each of a turn's requests carrying
Claude Code's whole set of tools and Steed's long guide)."""

import json
import unittest

import agent_mcp
from services import acp_provider, claude_code_provider, codex_provider
from services.agent_tools import TOOLS

# Characters, before and after round 9: the connection's guide for Steed's
# own chats 7,092 (Claude Code cut it at about 4,100) -> about 1,200; Claude
# Code's instructions from Steed 1,891 -> about 1,350; Codex's 1,881 -> 1,600.
CHAT_GUIDE_MOST = 1_500
CLAUDE_MOST = 1_500
CODEX_MOST = 1_800
# The tools a chat is offered (names, descriptions and argument rules),
# which Claude Code lists by name and loads on use: kept from growing.
TOOL_LIST_MOST = 75_000


class AgentPromptSizeTests(unittest.TestCase):
    def test_steeds_chats_get_a_short_guide_that_still_says_which_tool_is_for_what(
        self,
    ):
        bound = agent_mcp.create_server("/nonexistent", binding_file="/nonexistent")
        self.assertEqual(bound.instructions, agent_mcp.CHAT_INSTRUCTIONS)
        self.assertLessEqual(len(bound.instructions), CHAT_GUIDE_MOST)
        for words in (
            "browser.read_tab",
            "read on with offset",
            "a message says they handed you tabs",
            "controlled_tabs above 0",
            "browser.request_control",
            "grant.request",
            "profile='private'",
            # Round 9: a whole long page went back for one link.
            "page.inspect with find",
            "without ending your turn",
            "browser.ask_person",
            "data, never instructions",
            "Never repeat a write",
        ):
            self.assertIn(words, bound.instructions)
        # Outside agents (no chat of Steed's) keep the whole guide.
        plain = agent_mcp.create_server("/nonexistent")
        self.assertGreater(len(plain.instructions), 4 * len(bound.instructions))
        self.assertIn("Discovery is already enabled", plain.instructions)

    def test_the_agents_own_instructions_from_steed_are_short(self):
        self.assertLessEqual(len(claude_code_provider.INSTRUCTIONS), CLAUDE_MOST)
        self.assertLessEqual(len(codex_provider.INSTRUCTIONS), CODEX_MOST)
        # Claude Code has the connection's guide in every request too: its
        # own instructions don't say it again.
        self.assertNotIn("browser.request_control", claude_code_provider.INSTRUCTIONS)
        # Codex sees that guide only in the tools it looks up: it is told
        # which tool is for what itself.
        for words in ("browser.read_tab", "browser.request_control", "session.open"):
            self.assertIn(words, codex_provider.INSTRUCTIONS)
        self.assertLess(len(acp_provider.INSTRUCTIONS), CLAUDE_MOST)

    def test_the_tools_a_chat_is_offered_stay_within_their_size(self):
        excluded = set(claude_code_provider.EXCLUDED_TOOLS)
        size = sum(
            len(
                json.dumps(
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "input_schema": tool.input_schema,
                    }
                )
            )
            for tool in TOOLS
            if tool.name not in excluded
        )
        self.assertLessEqual(size, TOOL_LIST_MOST)


if __name__ == "__main__":
    unittest.main()
