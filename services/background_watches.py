"""Keep checking while Steed is closed (Watches → Keep checking while Steed
is closed): how watches are checked when Steed isn't open.

- "off" (the default until you choose): only while Steed is open;
- "timer": a systemd user timer runs `steed --check-watches` every 15
  minutes (browser.watch_check), which checks the watches that are due and
  quits;
- "own": you run that command yourself, from a scheduler of your own.

Steed asks before turning it on (after your first watch, or on the Watches
page): it adds something to your system, and a watch that asks your agent
uses your plan's usage or tokens whether Steed is open or not.
"""

KEY = "watch_background"
CHOICES = (
    ("off", "Only while Steed is open"),
    ("timer", "Also while it's closed, with a timer on this computer"),
    ("own", "Also while it's closed, from my own scheduler"),
)
MODES = tuple(value for value, _ in CHOICES)


def mode(config):
    """How watches are checked while Steed is closed: one of MODES."""
    value = config.get(KEY, "off") if config is not None else "off"
    return value if value in MODES else "off"
