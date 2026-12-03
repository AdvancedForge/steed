"""A stand-in for systemctl: notes each call's arguments (a JSON list a line,
in FAKE_SYSTEMCTL_LOG) and fails, as systemctl does, when one of them is
FAKE_SYSTEMCTL_FAIL."""

import json
import os
import sys

with open(os.environ["FAKE_SYSTEMCTL_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
failing = os.environ.get("FAKE_SYSTEMCTL_FAIL")
if failing and failing in sys.argv[1:]:
    print("Failed to enable unit: Unit file is masked.", file=sys.stderr)
    sys.exit(1)
