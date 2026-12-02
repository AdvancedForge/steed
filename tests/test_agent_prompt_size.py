"""What Steed adds to every request its agents make, measured: their
instructions and the Steed connection's guide stay short (round 8's review:
one page question cost 177k tokens, each of a turn's requests carrying
Claude Code's whole set of tools and Steed's long guide)."""

import asyncio
import json
import unittest

import agent_mcp
from services import acp_provider, claude_code_provider, codex_provider
from services.agent_tools import TOOLS

# Characters, before and after round 9: the connection's guide for Steed's
# own chats 7,092 (Claude Code cut it at about 4,100) -> about 1,200; Claude
# Code's instructions from Steed 1,891 -> about 1,350; Codex's 1,881 -> 1,600.
# Round 13: 1,459, 1,474 -> 1,348 and 1,796 -> 1,670 (the page rule said once,
# shorter), and read_tab's description, now in every Claude Code request,
# 1,097 -> 786.
CHAT_GUIDE_MOST = 1_470
CLAUDE_MOST = 1_400
CODEX_MOST = 1_700
READ_TAB_MOST = 800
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

    def test_codex_is_told_how_to_call_steeds_tools_without_looking_them_up(self):
        # Round 9: on each page question that read on, Codex's first model
        # call only listed its tools to find read_tab's name (everyday:
        # 18,079 of the turn's 59,358 input tokens; ai: 20,702 of 68,391).
        provider = codex_provider.CodexProvider()
        said = codex_provider.calling_steed(provider.server_name)
        call = f"tools.mcp__{provider.server_name}__steed_browser_read_tab("
        self.assertIn(call, said)
        read_tab = next(t for t in TOOLS if t.command == "browser.read_tab")
        self.assertEqual(read_tab.name, "steed_browser_read_tab")
        for argument in read_tab.input_schema["properties"]:
            self.assertIn(f"{argument}:", said)
        self.assertIn("without looking them up", said)
        # Printed whole, an answer is escaped twice: the rest of everyday's
        # PCMag page was 13,220 characters for 6,576 of Steed's answer.
        self.assertIn("text(r.content[0].text)", said)
        self.assertLess(len(said), 400)
        # And it goes with each chat Codex starts.
        sent = []
        provider._request = lambda method, params, _then: sent.append(params)
        provider.discovery, provider.binding_file = "/nonexistent", "/nonexistent"
        provider.cwd = "/nonexistent"
        provider._config({"config": {}})
        self.assertIn(said, sent[0]["developerInstructions"])

    def test_the_page_tools_skip_claude_codes_tool_search(self):
        # Round 12: everyday's first page question spent a whole request
        # (15,338 tokens) on Claude Code's tool search, only to load
        # read_tab; marked always loaded, it is in the first request.
        from mcp import types

        for binding in ("/nonexistent", None):
            server = agent_mcp.create_server("/nonexistent", binding_file=binding)
            handler = server.request_handlers[types.ListToolsRequest]
            listed = asyncio.run(handler(types.ListToolsRequest(method="tools/list")))
            loaded = {
                tool.name
                for tool in listed.root.tools
                if (tool.meta or {}).get("anthropic/alwaysLoad") is True
            }
            self.assertEqual(
                loaded, {"steed_browser_read_tab", "steed_browser_read_tab_status"}
            )
        # Few and small: every request of every chat carries them.
        size = sum(
            len(json.dumps([t.description, t.input_schema]))
            for t in TOOLS
            if t.command in agent_mcp.ALWAYS_LOADED
        )
        self.assertLess(size, 1_400)
        read_tab = next(t for t in TOOLS if t.command == "browser.read_tab")
        self.assertLessEqual(len(read_tab.description), READ_TAB_MOST)

    def test_every_chat_names_steeds_tools_the_same_so_the_cache_carries_over(self):
        # Round 13: the tools and instructions come first in every request;
        # with a new random name for Steed's connection in each chat (now
        # that read_tab is always loaded, among the tools), a chat's first
        # request couldn't read what other chats had cached (round 12: 5,890
        # tokens read, not written, when another chat had run that hour).
        first, second = (claude_code_provider.ClaudeCodeProvider() for _ in "ab")
        self.assertEqual(first.server_name, second.server_name)
        codex = [codex_provider.CodexProvider() for _ in "ab"]
        self.assertEqual(codex[0].server_name, codex[1].server_name)
        sent = []
        for provider, inherited in zip(
            codex, ({}, {codex[1].server_name: {}}), strict=True
        ):
            provider._request = lambda method, params, _then: sent.append(params)
            provider.discovery, provider.binding_file = "/nonexistent", "/nonexistent"
            provider.cwd = "/nonexistent"
            provider._config({"config": {"mcp_servers": inherited}})
        self.assertEqual(
            sent[0]["developerInstructions"].count(codex_provider.CHAT_SERVER), 2
        )
        # Your own Codex config has a server of that name: one of its own.
        self.assertNotEqual(codex[1].server_name, codex_provider.CHAT_SERVER)
        self.assertIn(codex[1].server_name, sent[1]["config"]["mcp_servers"])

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
