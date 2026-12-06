"""Recorded agent turns (tests/fixtures/recordings) have the shapes the
agents themselves send: each Codex message is checked against the schema of
the Codex app-server installed here (codex app-server generate-json-schema;
skipped without Codex), as is what Steed sends to pause a reply."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

RECORDINGS = Path(__file__).resolve().parent / "fixtures" / "recordings"


def steps(name, names):
    def filled(value):
        if isinstance(value, str):
            return names.get(value, value)
        if isinstance(value, list):
            return [filled(item) for item in value]
        if isinstance(value, dict):
            return {key: filled(item) for key, item in value.items()}
        return value

    lines = (RECORDINGS / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    return [filled(json.loads(line)) for line in lines if '"step"' in line]


@unittest.skipUnless(shutil.which("codex"), "Codex isn't installed here.")
class CodexRecordingTests(unittest.TestCase):
    def test_the_recorded_turn_has_the_installed_codexs_shapes(self):
        from jsonschema import Draft7Validator

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        subprocess.run(
            ["codex", "app-server", "generate-json-schema", "--out", folder.name],
            check=True,
            capture_output=True,
            timeout=60,
        )
        schema = Path(folder.name)

        def validator(path):
            return Draft7Validator(json.loads((schema / path).read_text()))

        sent = validator("ServerNotification.json")
        started = validator("v2/TurnStartResponse.json")
        interrupt = validator("v2/TurnInterruptParams.json")
        answered = validator("v2/TurnInterruptResponse.json")
        found = steps("codex_paused_turn", {"$thread": "t-1", "$turn": "u-1"})
        self.assertEqual(
            [step["step"] for step in found].count("await"), 1, "one pause"
        )
        for step in found:
            message = step["message"]
            check = {"emit": sent, "reply": started, "await": answered}[step["step"]]
            errors = [error.message for error in check.iter_errors(message)]
            self.assertEqual(errors, [], message)
            if step["step"] == "await":
                # What Steed sends to pause the reply (CodexProvider.interrupt).
                self.assertEqual(step["method"], "turn/interrupt")
                errors = [e.message for e in interrupt.iter_errors(step["params"])]
                self.assertEqual(errors, [], step["params"])


class ClaudeCodeRecordingTests(unittest.TestCase):
    def test_the_recorded_turn_is_claude_codes_stream(self):
        found = steps("claude_code_paused_turn", {"$session": "s", "$request": "r"})
        kinds = [step["message"]["type"] for step in found]
        self.assertEqual(kinds[0], "system")
        self.assertEqual(kinds[-1], "result")
        # Its stream events say which message they belong to only through
        # message_start (Claude Code adds no api_message_id).
        events = [s["message"] for s in found if s["message"]["type"] == "stream_event"]
        self.assertTrue(events)
        self.assertFalse(any("api_message_id" in event for event in events))
        (paused,) = [step for step in found if step["step"] == "await"]
        self.assertEqual(paused["subtype"], "interrupt")
        self.assertEqual(paused["message"]["response"]["request_id"], "r")


if __name__ == "__main__":
    unittest.main()
