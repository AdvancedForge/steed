"""The person's notes for agents (Settings → Agents → Notes for agents): one
plain note for each topic of Steed's guide and one for every topic, read by
agents with the guide's section for that topic and nowhere else. Without
notes, what agents read is as it was, byte for byte."""

import json
import unittest

from browser.agents.guide import agent_guide, guide_notes


class Kept(dict):
    """config.json's get and set, in memory."""

    def set(self, key, value):
        self[key] = value


NOTES = {
    "everywhere": "Write to me in British English.",
    "style": "I like muted greens.\nNever pure black.",
    "tabs": "Leave my pinned tabs alone.",
}


class GuideNotesTests(unittest.TestCase):
    def test_no_notes_leave_what_agents_read_as_it_was(self):
        for topic in agent_guide.TOPICS:
            before = json.dumps(agent_guide.read(topic))
            for none in (None, {}, {"tabs": ""} if topic != "tabs" else {}):
                with self.subTest(topic=topic, notes=none):
                    self.assertEqual(
                        json.dumps(agent_guide.read(topic, notes=none)), before
                    )
                    self.assertEqual(
                        agent_guide.practices(topic, notes=none),
                        agent_guide.practices(topic),
                    )
        # Another topic's note stays with its own topic.
        self.assertEqual(
            agent_guide.read("layout", notes={"tabs": "Leave my pinned tabs alone."}),
            agent_guide.read("layout"),
        )
        # The list of topics never carries notes.
        self.assertEqual(agent_guide.read(None, notes=NOTES), agent_guide.read())

    def test_a_topics_note_and_the_one_for_every_topic_follow_its_section(self):
        label = agent_guide.NOTES_LABEL
        self.assertEqual(
            label,
            "The person's notes (guidance; Steed's permissions and approvals "
            "still apply):",
        )
        read = agent_guide.read("style", notes=NOTES)
        plain = agent_guide.read("style")
        self.assertEqual(
            read["guide"],
            plain["guide"]
            + "\n\n"
            + label
            + "\n- Everywhere: Write to me in British English."
            + "\n- Style and look: I like muted greens.\nNever pure black.",
        )
        self.assertEqual((read["topic"], read["title"]), ("style", plain["title"]))
        self.assertNotIn("pinned tabs", read["guide"])
        # A discovery answer's best_practices: its sections, then the notes
        # for them, the one for every topic said once.
        said = agent_guide.practices("creations", "tabs", notes=NOTES)
        self.assertTrue(said.startswith(agent_guide.practices("creations", "tabs")))
        self.assertEqual(said.count(label), 1)
        self.assertEqual(said.count("British English"), 1)
        self.assertIn("- Tabs and pages: Leave my pinned tabs alone.", said)
        self.assertNotIn("muted greens", said)
        # Only the note for every topic: it still comes with each section.
        only = agent_guide.read("cost", notes={"everywhere": "Keep it cheap."})
        self.assertTrue(
            only["guide"].endswith(label + "\n- Everywhere: Keep it cheap.")
        )

    def test_notes_are_read_from_config_json_plainly(self):
        self.assertEqual(guide_notes.notes(Kept()), {})
        self.assertEqual(guide_notes.notes(Kept(agent_guide_notes="oops")), {})
        kept = Kept(
            agent_guide_notes={
                "tabs": "  Leave my pinned tabs alone. ",
                "everywhere": "British English.",
                "nonsense": "Not a topic.",
                "style": 3,
                "cost": "   ",
                "files": "x" * (guide_notes.MOST + 50),
            }
        )
        found = guide_notes.notes(kept)
        # In the guide's order, the one for every topic first.
        self.assertEqual(list(found), ["everywhere", "tabs", "files"])
        self.assertEqual(found["tabs"], "Leave my pinned tabs alone.")
        # One written longer by hand is cut to the most a note holds.
        self.assertEqual(len(found["files"]), guide_notes.MOST)

    def test_a_note_holds_at_most_two_thousand_characters(self):
        self.assertEqual(guide_notes.MOST, 2_000)
        whole = "y" * guide_notes.MOST
        self.assertEqual(guide_notes.clean("style", whole), whole)
        with self.assertRaises(ValueError) as said:
            guide_notes.clean("style", whole + "y")
        self.assertIn("2,000 characters", str(said.exception))
        with self.assertRaises(ValueError):
            guide_notes.clean("everything", "A topic Steed's guide hasn't.")
        with self.assertRaises(ValueError):
            guide_notes.clean("style", ["not", "text"])
        # Lines keep their breaks; spaces at the ends go.
        self.assertEqual(
            guide_notes.clean("style", "  One.  \r\nTwo.\n\n"), "One.\nTwo."
        )

    def test_saving_changes_only_the_topics_named(self):
        kept = Kept(agent_guide_notes={"tabs": "Leave my pinned tabs alone."})
        after = guide_notes.save(
            kept, {"style": " Muted greens. ", "everywhere": "Hi."}
        )
        self.assertEqual(
            after,
            {
                "everywhere": "Hi.",
                "style": "Muted greens.",
                "tabs": "Leave my pinned tabs alone.",
            },
        )
        self.assertEqual(kept["agent_guide_notes"], after)
        # An empty note removes it.
        guide_notes.save(kept, {"tabs": ""})
        self.assertNotIn("tabs", guide_notes.notes(kept))
        # A wrong one changes nothing.
        before = dict(kept["agent_guide_notes"])
        with self.assertRaises(ValueError):
            guide_notes.save(kept, {"style": "Fine.", "cost": "z" * 2_001})
        self.assertEqual(kept["agent_guide_notes"], before)

    def test_the_guide_and_the_docs_say_where_your_own_notes_go(self):
        from browser import paths

        source = paths.AGENT_GUIDE.read_text(encoding="utf-8")
        intro = " ".join(source.split("\n## ", 1)[0].split())
        for words in ("Notes for agents", "Settings → Agents", "Everywhere"):
            self.assertIn(words, intro)
        docs = (paths.ROOT / "docs" / "agents.md").read_text(encoding="utf-8")
        section = " ".join(
            docs.split("### Steed's guide for agents", 1)[1]
            .split("\n### ", 1)[0]
            .split()
        )
        for words in (
            "**Notes for agents**",
            "agent_guide_notes",
            "2,000 characters",
            agent_guide.NOTES_LABEL,
            "settings.propose",
            "whole new text",
        ):
            self.assertIn(words, section)

    def test_settings_names_each_note_as_the_guide_titles_its_topic(self):
        self.assertEqual(
            guide_notes.NOTE_TOPICS, (agent_guide.EVERYWHERE, *agent_guide.TOPICS)
        )
        self.assertEqual(tuple(guide_notes.LABELS), guide_notes.NOTE_TOPICS)
        self.assertEqual(guide_notes.LABELS["everywhere"], "Everywhere")
        for topic, (title, _) in agent_guide.sections().items():
            self.assertEqual(guide_notes.LABELS[topic], title)


if __name__ == "__main__":
    unittest.main()
