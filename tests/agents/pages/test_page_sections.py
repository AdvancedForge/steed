"""A page's text by its sections, and the places in it that mention words."""

import unittest

from browser.agents.pages.page_sections import (
    outline,
    passages,
    passages_text,
    sections,
)

# Round 13's Horse page, one long line of its Sleep patterns section: the
# answer ("2.9 hours per day") is 400 characters after the first "sleep".
LINE = (
    "Unlike humans, horses do not sleep in a solid, unbroken period of time, "
    "but take many short periods of rest. Horses spend four to fifteen hours "
    "a day in standing rest, and from a few minutes to several hours lying "
    "down. Total sleep time in a 24-hour period may range from several "
    "minutes to a couple of hours, mostly in short intervals of about 15 "
    "minutes each. The average sleep time of a domestic horse is said to be "
    "2.9 hours per day."
)
TEXT = (
    "## Behavior\n"
    + "Horses are herd animals with a clear hierarchy. " * 20
    + "\n### Sleep patterns\n"
    + LINE
    + "\n## Taxonomy and evolution\n"
    + "Horses evolved from small multi-toed animals over 50 million years. " * 20
)


class PassagesTests(unittest.TestCase):
    def test_places_close_together_come_as_one_piece_with_all_of_them(self):
        pieces, count, rest = passages(TEXT, "sleep")
        self.assertEqual((count, rest), (3, None))
        (piece,) = pieces
        at, section, words = piece
        self.assertEqual(section, "Sleep patterns")
        self.assertTrue(TEXT[at:].startswith(words.split(" ")[0]))
        self.assertIn("2.9 hours per day", words)
        self.assertTrue(passages_text(pieces).startswith(f"[at {at}, Sleep patterns] "))

    def test_a_question_finds_the_line_with_its_rare_words_up_to_the_last(self):
        question = "how long do horses sleep per day"
        # "horses" is on every line, "sleep" only on one: that line is the
        # best, read on to the last word asked for ("day").
        (best,) = passages(TEXT, question, most=1)[0]
        self.assertEqual(best[1], "Sleep patterns")
        self.assertIn("2.9 hours per day", best[2])
        pieces, count, _ = passages(TEXT, question)
        self.assertGreaterEqual(count, 3)  # Each line with any of the words.
        self.assertEqual([p[1] for p in pieces], [p[1] for p in sorted(pieces)])

    def test_nothing_and_the_sections_of_the_rest(self):
        self.assertEqual(passages(TEXT, "zebra"), ([], 0, None))
        found = sections(TEXT)
        self.assertEqual(
            [title for _, title, _, _ in found],
            ["Behavior", "Sleep patterns", "Taxonomy and evolution"],
        )
        start = found[1][2]
        self.assertEqual(
            outline(TEXT, start).splitlines()[0],
            f"### Sleep patterns ({start}, {found[1][3]})",
        )


if __name__ == "__main__":
    unittest.main()
