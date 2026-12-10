"""Which assistant does Steed's quick jobs: your sidebar agent.

Write it for me, Help Me Write, history topics, Find a page you saw,
organizing tabs, and the ask, decide and watch steps of automations and
watches each send one question to an assistant. They use your agent in the
sidebar (the one new chats use) with the model chosen for it, without a
second question; Settings → Agents → Quick jobs picks another ("watch_agent",
"" for the sidebar's).
"""

from browser.agents.providers import agent_once, local_models


def choose(config, key):
    """Remember ``key`` as the assistant for quick jobs."""
    if key not in dict(agent_once.helper_choices(config)):
        raise ValueError("That assistant is not available.")
    if key.startswith(local_models.PREFIX):
        local_models.choose(config, key)  # It stays offered from now on.
        return
    config.set("watch_agent", key)


def ensure(window, then):
    """Call ``then(command)`` with the assistant for quick jobs: the one
    picked in Settings → Agents → Quick jobs, else your sidebar agent (else
    the one a new chat would use). ``then(None)`` when there is none."""
    then(agent_once.agent_command(window.config))
