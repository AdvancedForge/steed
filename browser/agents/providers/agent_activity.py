"""What agents did on one day, from the task journal: for steed:activity.

The journal already records each step (with site origins, never page text);
this counts them per task: sites visited, pages read, actions and forms,
downloads, times an agent asked you, permissions, and the tokens and cost the
agent's own runtime reported (never an estimate).
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlsplit

READS = {"page.inspected", "page.captured", "tab_read.approved"}
OPENS = {"session.opened", "session.live_adopted", "page.navigation_finished"}
# What Steed asked you, and your answers. A grant your settings allowed
# without asking (Read public sites, a site set to Allow, an approval you
# saved, account access) is not a question you were asked: it counts as
# allowed by your settings. Steed's own refusals (permission.denied: a step
# outside what was allowed, a site set to Never, after Deny for this chat)
# are not yours either (round 13, ai: "asked for permission 4 times (1
# refused)" when the person refused nothing and was asked 3 times).
ASKED = {"tab_read.requested", "signin.requested"}
APPROVED = {"tab_read.approved"}
REFUSED = {"grant.denied", "tab_read.denied"}
BLOCKED = {"permission.denied"}


@dataclass
class TaskDay:
    task_id: str
    objective: str
    agent: str = ""
    first: str = ""
    last: str = ""
    sites: set = field(default_factory=set)
    pages_opened: int = 0
    pages_read: int = 0
    pages_attached: int = 0  # Sent along with your messages (counted as read).
    actions: int = 0
    forms: int = 0
    downloads: int = 0
    asked_you: int = 0
    # Times Steed asked you, and what you said.
    permissions_asked: int = 0
    permissions_approved: int = 0
    permissions_refused: int = 0
    # Allowed by your settings without asking you.
    permissions_auto: int = 0
    # Steps Steed refused on its own (not allowed by what you set).
    permissions_blocked: int = 0
    messages: int = 0
    # Looked things up with its own web tools, outside Steed (Codex's and
    # Claude Code's web search and fetch).
    web_lookups: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0
    turns: int = 0
    turns_with_cost: int = 0
    # What the agent's use comes out of, where it said (BILLING): Codex
    # reports tokens, not dollars, and on a ChatGPT plan a question has no
    # price of its own.
    billing: str = ""
    # The plan's name, where the agent said it (PLAN_NAMES): "Max", "Plus".
    plan: str = ""
    # A reply is under way: its tokens count in as they come, its cost only
    # when it ends (the runtime says it then; Steed doesn't estimate it).
    pending: bool = False

    @property
    def tokens(self):
        return self.input_tokens + self.output_tokens


def day_bounds(day: date, days=1):
    """Local days (from day, for days) as UTC ISO bounds, matching the
    journal's timestamps."""
    start = datetime.combine(day, time.min).astimezone()
    end = datetime.combine(day + timedelta(days=days), time.min).astimezone()
    return (
        start.astimezone(timezone.utc).isoformat(),
        end.astimezone(timezone.utc).isoformat(),
    )


# Tell me when a day's reported cost passes this, in US dollars, until you
# choose otherwise in Agent activity (0: never).
COST_ALERT = 5.0


def cost_alert(config):
    """The day's cost to tell you about: your choice, else COST_ALERT."""
    value = config.get("agent_cost_alert", COST_ALERT) if config is not None else 0
    try:
        return max(0.0, float(value or 0.0))
    except (TypeError, ValueError):
        return COST_ALERT


# Ask before one chat's reported cost passes this, in US dollars: off (0)
# until you choose an amount in Agent activity.
CHAT_COST_ASK = "agent_chat_cost_ask"


def chat_cost_ask(config):
    """The amount a chat may reach before Steed holds it and asks, or 0."""
    value = config.get(CHAT_COST_ASK, 0) if config is not None else 0
    try:
        return max(0.0, float(value or 0.0))
    except (TypeError, ValueError):
        return 0.0


# The amounts offered, in Settings → Agents → Spending, on Agent activity
# and where a chat's use is shown (its usage ring); or one of your own.
CHAT_COST_ASKS = (0.0, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0)
DAY_COST_ALERTS = (0.0, 1.0, 2.0, 5.0, 10.0, 20.0)
OTHER_AMOUNT = "__other"
COST_MOST = 1000.0
SPENDING_KEYS = {"chat": CHAT_COST_ASK, "day": "agent_cost_alert"}


def dollars(value):
    """$5, or $7.50 for an amount with cents."""
    return f"${value:.0f}" if float(value).is_integer() else f"${value:.2f}"


def spending(config):
    """Both amounts now and the choices for each, as [value, label] pairs
    ("0" is never): for Settings → Agents and Agent activity."""
    now = {"chat": chat_cost_ask(config), "day": cost_alert(config)}
    offered = {"chat": CHAT_COST_ASKS, "day": DAY_COST_ALERTS}
    state = {}
    for kind, amount in now.items():
        choices = [
            [f"{value:g}", dollars(value) if value else "Never"]
            for value in offered[kind]
        ]
        if amount not in offered[kind]:
            choices.append([f"{amount:g}", f"{dollars(amount)} (yours)"])
        state[kind] = f"{amount:g}"
        state[kind + "_choices"] = choices + [[OTHER_AMOUNT, "Other amount…"]]
    return state


def set_spending(config, kind, value):
    """Set one of the two amounts from a choice ("2.5"), or one you typed
    ("$2.50"); False for anything else."""
    if kind not in SPENDING_KEYS or not isinstance(value, str):
        return False
    try:
        amount = round(float(value.strip().lstrip("$")), 2)
    except ValueError:
        return False
    offered = CHAT_COST_ASKS if kind == "chat" else DAY_COST_ALERTS
    if amount not in offered and not 0 < amount <= COST_MOST:
        return False
    config.set(SPENDING_KEYS[kind], amount)
    return True


# A quiet line in a chat once it passes this many tokens (the user's call,
# 2026-12-02): long tasks read the whole chat again at each step, and a new
# chat starts small. Said once, where the chat passed it; never a limit or a
# question (the spending ask stays Never). 0: never. Settings → Agents →
# Spending; config agent_long_chat_note.
LONG_CHAT = "agent_long_chat_note"
LONG_CHAT_TOKENS = 250_000
LONG_CHAT_CHOICES = (0, 100_000, 250_000, 500_000, 1_000_000)
LONG_CHAT_MOST = 10_000_000


def long_chat_note(config):
    """How many tokens a chat passes before its note, or 0 for never."""
    value = config.get(LONG_CHAT, LONG_CHAT_TOKENS) if config is not None else 0
    return value if type(value) is int and 0 <= value <= LONG_CHAT_MOST else 0


def long_chat_choices(config):
    """The note's amount now and its choices, as [value, label] pairs."""
    now = long_chat_note(config)
    choices = [
        [str(value), tokens_text(value) if value else "Never"]
        for value in LONG_CHAT_CHOICES
    ]
    if now not in LONG_CHAT_CHOICES:
        choices.append([str(now), f"{tokens_text(now)} (yours)"])
    return {"value": str(now), "choices": choices + [[OTHER_AMOUNT, "Other amount…"]]}


def set_long_chat_note(config, value):
    """Set it from a choice ("250000") or one you typed ("300k", "1.5M
    tokens"); False for anything else."""
    if not isinstance(value, str):
        return False
    text = value.strip().lower().removesuffix("tokens").strip().replace(",", "")
    scale = {"k": 1_000, "m": 1_000_000}.get(text[-1:], 1)
    try:
        amount = round(float(text[:-1] if scale > 1 else text) * scale)
    except ValueError:
        return False
    if amount not in LONG_CHAT_CHOICES and not 0 < amount <= LONG_CHAT_MOST:
        return False
    config.set(LONG_CHAT, amount)
    return True


def long_chat_passed(store, task_id, tokens):
    """Where this chat passed tokens (the journal sequence of the agent's
    report that took it past them), or None while it hasn't."""
    if not tokens:
        return None
    total = TaskDay("", "")
    events = store.recent_events(task_id, limit=1000, kinds=("agent.usage",))
    for event in sorted(events, key=lambda e: e.sequence):
        add_usage(total, event.payload)
        if total.tokens >= tokens:
            return event.sequence
    return None


def chat_cost(store, task_id):
    """What the agent reported this chat cost so far, in US dollars."""
    total = TaskDay("", "")
    for event in store.recent_events(task_id, limit=1000, kinds=("agent.usage",)):
        add_usage(total, event.payload)
    return total.cost_usd


def cost_on(store, day: date):
    """What assistants reported spending on a local day, in US dollars."""
    start, end = day_bounds(day)
    return sum(
        float(event.payload.get("cost_usd"))
        for event in store.events_between(start, end, kinds=("agent.usage",))
        if isinstance(event.payload.get("cost_usd"), (int, float))
        and event.payload["cost_usd"] >= 0
    )


def spent(store, today: date):
    """What each assistant reported using on this local day and in this
    month so far: {"today": {agent: TaskDay}, "month": {agent: TaskDay}}."""
    month = today.replace(day=1)
    start, end = day_bounds(month, (today - month).days + 1)
    today_start, _ = day_bounds(today)
    periods = {"today": {}, "month": {}}
    for event in store.events_between(start, end, kinds=("agent.usage",)):
        name = str(event.payload.get("agent") or "Other")[:80]
        wanted = ("month", "today") if event.created_at >= today_start else ("month",)
        for period in wanted:
            add_usage(periods[period].setdefault(name, TaskDay("", "")), event.payload)
    return periods


# Where an agent's use comes out of, as the agent said (its usage reports'
# "billing"), in words: Codex on a ChatGPT plan or with an API key, Claude
# Code on a Claude plan or with an API key.
BILLING = {
    "chatgpt_plan": "your ChatGPT plan",
    "openai_api": "your OpenAI API account",
    "claude_plan": "your Claude plan",
    "anthropic_api": "your Anthropic API key",
    # A quick job a model of yours answered (browser.agents.providers.local_models).
    "local": "this computer",
    "own_server": "your own server",
}
# On a plan, a question has no price of its own: its tokens count toward the
# plan's usage limits (a cost reported is what it would be at API prices).
PLANS = frozenset({"chatgpt_plan", "claude_plan"})
# The plans an agent names (Claude Code's account says "Claude Max", Codex's
# account/read "plus"), as their makers write them. Only the plan's kind and
# name are kept, never the account, e-mail or organization; a name not in
# these lists is left unsaid rather than guessed at.
PLAN_NAMES = {
    "claude_plan": {
        "pro": "Pro",
        "max": "Max",
        "ultra": "Ultra",
        "team": "Team",
        "enterprise": "Enterprise",
    },
    "chatgpt_plan": {
        "free": "Free",
        "go": "Go",
        "plus": "Plus",
        "pro": "Pro",
        "prolite": "Pro Lite",
        "promax": "Pro Max",
        "team": "Team",
        "business": "Business",
        "enterprise": "Enterprise",
        "edu": "Edu",
    },
}
PLAN_MAKERS = {"claude_plan": "Claude", "chatgpt_plan": "ChatGPT"}
# Said when the agent didn't say what its use comes out of.
NOT_REPORTED = "plan not reported"


# What each agent last said its use comes out of in a chat this run (its
# kind and plan's name), for quick jobs, whose command line doesn't say it.
_REPORTED = {}


def remember_billing(agent, billing, plan=None):
    """An agent's chat said what its use comes out of (billing, plan)."""
    if billing in BILLING:
        _REPORTED[agent] = {"billing": billing, **({"plan": plan} if plan else {})}


def known_billing(agent):
    """What the agent last said its use comes out of, or {}."""
    return dict(_REPORTED.get(agent, {}))


def plan_name(billing, value):
    """A plan's name as an agent reported it ("Claude Max", "max", "plus")
    in its maker's words ("Max", "Plus"), or None when it is not one of the
    plans of that kind (billing)."""
    if not isinstance(value, str) or len(value) > 60:
        return None
    key = value.strip().lower()
    for maker in PLAN_MAKERS.values():
        key = key.removeprefix(maker.lower() + " ")
    return PLAN_NAMES.get(billing, {}).get(key.replace(" ", "").replace("_", ""))


def billed_words(billing, plan=None):
    """What an agent's use comes out of, in words: "your Claude Max plan",
    "your ChatGPT plan", "your Anthropic API key"; "" when it didn't say."""
    if billing in PLAN_MAKERS and plan in PLAN_NAMES[billing].values():
        return f"your {PLAN_MAKERS[billing]} {plan} plan"
    return BILLING.get(billing, "")


def used_words(name, day: TaskDay):
    """One assistant's use in plain words, in the unit it reported, and what
    it comes out of: "Claude Code $0.74 on your Anthropic API key", "Codex
    276k tokens on your ChatGPT Plus plan" (Steed never prices tokens it was
    not given a price for). On a plan, tokens, as the chat's line says it
    ("Claude Code 688k tokens on your Claude Max plan"); "(plan not
    reported)" when the agent didn't say."""
    billed = billed_words(day.billing, day.plan)
    whose = f" on {billed}" if billed else f" ({NOT_REPORTED})"
    if day.turns_with_cost and day.billing not in PLANS:
        return f"{name} ${day.cost_usd:.2f}" + whose
    return f"{name} {tokens_text(day.tokens)}" + whose


def _period_words(agents):
    """One period's use, per assistant, biggest first ("Claude Code $0.74 ·
    Codex 276k tokens on your ChatGPT plan"): dollars and tokens are never
    added together (round 9 read "$0.74 + 276k tokens")."""
    return " · ".join(
        used_words(name, day)
        for name, day in sorted(agents.items(), key=lambda item: -item[1].tokens)
    )


def spent_words(store, today: date):
    """What agents have used so far, for the chat list: {"line": "Used today:
    Claude Code $0.74 · Codex 276k tokens on your ChatGPT plan", a second
    line for the month when it differs, "detail": the same with each one's
    tokens, and what the numbers are}; {} when no assistant reported
    anything this month."""
    periods = spent(store, today)
    if not periods["month"]:
        return {}
    shown = [("today", "Used today")] if periods["today"] else []
    if _period_words(periods["month"]) != _period_words(periods["today"]):
        shown.append(("month", "This month"))
    line = "\n".join(f"{label}: {_period_words(periods[key])}" for key, label in shown)

    def each(agents):
        return ", ".join(
            f"{used_words(name, day)} (${day.cost_usd:.2f} at API prices)"
            if day.turns_with_cost and day.billing in PLANS
            else f"{name} {billed_line(day)}"
            if day.turns_with_cost
            else used_words(name, day)
            for name, day in sorted(agents.items(), key=lambda item: -item[1].tokens)
        )

    detail = " ".join(
        f"{label}: {each(periods[key])}."
        for key, label in (("today", "Today"), ("month", "This month"))
        if periods[key]
    )
    tokens_only = sorted(
        name for name, day in periods["month"].items() if not day.turns_with_cost
    )
    return {
        "line": line,
        "detail": detail
        + " Costs are what each assistant reported at API prices (on a plan they"
        " come out of its limits)."
        + (
            f" {' and '.join(tokens_only)} {'reports' if len(tokens_only) == 1 else 'report'}"
            " tokens, not dollars: on a plan (Codex's ChatGPT plan) they count"
            " toward its limits, with no price per question."
            if tokens_only
            else ""
        )
        + " Steed charges nothing and estimates nothing.",
    }


def _host(url):
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def add_usage(day_, payload):
    """Count one turn's reported tokens and cost (an agent.usage event)."""
    day_.agent = str(payload.get("agent") or day_.agent)[:80]
    if payload.get("billing") in BILLING:
        day_.billing = payload["billing"]
        plan = payload.get("plan")
        day_.plan = plan if plan in PLAN_NAMES.get(day_.billing, {}).values() else ""
    # A call reported after its turn ended belongs to that turn.
    if not payload.get("addendum"):
        day_.turns += 1
    for name in ("input_tokens", "output_tokens", "cached_tokens"):
        value = payload.get(name)
        if isinstance(value, int) and value > 0:
            setattr(day_, name, getattr(day_, name) + value)
    cost = payload.get("cost_usd")
    if isinstance(cost, (int, float)) and cost >= 0:
        day_.cost_usd += float(cost)
        day_.turns_with_cost += 1


def chat_usage(store, task_ids, so_far=None):
    """What the agent reported these chats (one, and those it carries on)
    used so far, as "58k tokens, $0.16"; "" when it reported nothing.
    so_far: the tokens of a reply still under way, counted in as it goes."""
    return usage_line(chat_total(store, task_ids, so_far))


def chat_usage_parts(store, task_ids, so_far=None):
    """chat_usage apart, to word it: {"tokens": "58k tokens", "cost": "$0.16",
    "partial": whether only some replies reported a cost}; {} when the agent
    reported nothing, and cost "" when it reported tokens only."""
    return usage_parts(chat_total(store, task_ids, so_far))


def usage_parts(total: TaskDay):
    """A chat_total's tokens and cost apart (chat_usage_parts)."""
    if not total.turns:
        return {}
    return {
        "tokens": tokens_text(total.tokens),
        "cost": f"${total.cost_usd:.2f}" if total.turns_with_cost else "",
        "partial": 0 < total.turns_with_cost < total.turns,
        # The reply under way adds its cost when it ends: "about $0.08 + …"
        # (round 9: "$0.08" stood still while its tokens went from 17k to
        # 219k, then jumped to $0.39).
        "pending": total.pending and bool(total.turns_with_cost),
        # Most of a long chat's tokens are its earlier messages read again
        # from the agent's prompt cache, priced at about a tenth: why many
        # tokens can cost little, and a chat that reads big pages much.
        "cached": cached_text(total),
        # On a plan (a ChatGPT or Claude plan): the tokens count toward its
        # limits, and a question has no price of its own (a cost reported is
        # what it would be at API prices).
        "plan": total.billing in PLANS,
        # Whose account the line can name (BILLING): the agent said.
        "billed": total.billing in BILLING,
    }


def cached_text(total: TaskDay):
    """ "250k of them read again from its cache, which costs less", when at
    least a quarter of the tokens were; else ""."""
    if not total.tokens or total.cached_tokens * 4 < total.tokens:
        return ""
    return (
        tokens_text(total.cached_tokens).removesuffix(" tokens").removesuffix(" token")
        + " of them read again from its cache, which costs less"
    )


def chat_total(store, task_ids, so_far=None):
    """The reported usage of these chats, added up (a TaskDay)."""
    total = TaskDay("", "")
    for task_id in task_ids:
        for event in store.recent_events(task_id, limit=1000, kinds=("agent.usage",)):
            add_usage(total, event.payload)
    if so_far:
        turns, priced = total.turns, total.turns_with_cost
        add_usage(total, so_far)
        # Its cost comes when it ends: not a turn without one.
        total.turns, total.turns_with_cost = turns or 1, priced
        total.pending = True
    return total


def summarize(store, day: date, *, days=1, objectives=None):
    """Per-task activity for local days (one, or a week ending on day when
    days=7), busiest first."""
    start, end = day_bounds(day - timedelta(days=days - 1), days)
    events = store.events_between(start, end)
    objectives = objectives if objectives is not None else {}
    tasks = {}
    operations = {}
    user_messages = {}
    # Grants per task: asked for, allowed by your settings, allowed by you.
    requested, automatic, approved = {}, {}, {}
    previous = {}
    for event in events:
        if event.task_id not in tasks:
            if event.task_id not in objectives:
                try:
                    objectives[event.task_id] = store.get(event.task_id).objective
                except KeyError:
                    objectives[event.task_id] = "Task"
            tasks[event.task_id] = TaskDay(event.task_id, objectives[event.task_id])
        day_ = tasks[event.task_id]
        day_.first = day_.first or event.created_at
        day_.last = event.created_at
        kind, payload = event.kind, event.payload
        url = payload.get("url") if isinstance(payload, dict) else None
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            host = _host(url)
            if host:
                day_.sites.add(host)
        if kind in READS:
            day_.pages_read += 1
        if kind in OPENS:
            day_.pages_opened += 1
        if kind == "page.action_requested":
            operations[payload.get("action_id")] = payload.get("operation")
        elif kind == "page.action_finished":
            day_.actions += 1
            if operations.get(payload.get("action_id")) == "submit":
                day_.forms += 1
        elif kind in ("page.click", "page.type", "page.key"):
            day_.actions += 1
        elif kind == "download.finished":
            day_.downloads += 1
        elif kind == "handoff.requested":
            day_.asked_you += 1
        elif kind == "conversation.updated":
            if payload.get("role") == "user":
                pages = payload.get("pages")
                user_messages[event.task_id, payload.get("message_id")] = (
                    pages if type(pages) is int and 0 < pages <= 20 else 0
                )
        elif kind == "agent.usage":
            add_usage(day_, payload)
        elif kind == "agent.web_lookup":
            day_.web_lookups += 1
            day_.agent = day_.agent or str(payload.get("agent") or "")[:80]
        if kind in ASKED:
            day_.permissions_asked += 1
        if kind in APPROVED:
            day_.permissions_approved += 1
        if kind in REFUSED:
            day_.permissions_refused += 1
        if kind in BLOCKED:
            day_.permissions_blocked += 1
        grant = payload.get("grant_id") if isinstance(payload, dict) else None
        if isinstance(grant, str):
            if kind == "grant.requested":
                requested.setdefault(event.task_id, set()).add(grant)
            elif kind == "grant.approved":
                approved.setdefault(event.task_id, set()).add(grant)
                reason = str(payload.get("reason") or "")
                # Approved by an approval you saved earlier, or by account
                # access, with no question now (a "remember" you just chose
                # comes with permission.remembered first: that was you).
                if reason == "account_access" or (
                    reason.startswith("saved_approval:")
                    and previous.get(event.task_id) != "permission.remembered"
                ):
                    automatic.setdefault(event.task_id, set()).add(grant)
            elif kind == "permission.auto_approved":
                automatic.setdefault(event.task_id, set()).add(grant)
        previous[event.task_id] = kind
    for task_id, day_ in tasks.items():
        auto = automatic.get(task_id, set())
        day_.permissions_asked += len(requested.get(task_id, set()) - auto)
        day_.permissions_approved += len(approved.get(task_id, set()) - auto)
        day_.permissions_auto += len(auto)
    for (task_id, _), pages in user_messages.items():
        tasks[task_id].messages += 1
        # Their text went to the agent with your message: it read them.
        tasks[task_id].pages_attached += pages
        tasks[task_id].pages_read += pages
    return sorted(
        tasks.values(),
        key=lambda t: (-(t.actions + t.pages_read + t.messages + t.turns), t.first),
    )


def background(automations, watches, day: date, *, days=1):
    """What ran by itself on these local days, beside the agents' work:
    each automation's runs and each watch's looks, as rows {"title",
    "first", "last", "line"} (UTC ISO times, as the journal's)."""
    start, end = day_bounds(day - timedelta(days=days - 1), days)

    def stamp(seconds):
        try:
            return datetime.fromtimestamp(float(seconds), timezone.utc).isoformat()
        except (TypeError, ValueError, OverflowError, OSError):
            return ""

    rows = []
    for item in automations.list() if automations is not None else []:
        runs = [
            run
            for run in automations.history(item["id"])
            if start <= stamp(run.get("started")) < end
        ]
        if runs:
            newest, oldest = runs[0], runs[-1]
            rows.append(
                {
                    "title": f"Automation “{item['name']}”",
                    "first": stamp(oldest.get("started")),
                    "last": stamp(newest.get("ended") or newest.get("started")),
                    **said(
                        f"Ran {plural(len(runs), 'time')}; last: ",
                        newest.get("outcome"),
                    ),
                    # What its agent steps reported using (quick jobs).
                    "usage": reports_line(
                        report
                        for run in runs
                        if isinstance(run.get("usage"), list)
                        for report in run["usage"]
                    ),
                }
            )
    for watch in watches.list() if watches is not None else []:
        looks = [
            look
            for look in watch.get("history") or []
            if start <= stamp(look.get("at")) < end
        ]
        if looks:
            rows.append(
                {
                    "title": f"Watch “{watch.get('title') or watch.get('url', '')}”",
                    "first": stamp(looks[0].get("at")),
                    "last": stamp(looks[-1].get("at")),
                    **said(
                        f"Steed looked {plural(len(looks), 'time')}; last: ",
                        looks[-1].get("found"),
                    ),
                    # What its agent reported using to judge the changes.
                    "usage": reports_line(look.get("usage") for look in looks),
                }
            )
    return sorted(rows, key=lambda row: row["first"])


def said(lead, last):
    """A background job's line: what it did and, cut at a word, what it
    last said ("line"), with the whole of it ("full") for hovering when cut
    (round 9: lines stopped mid-word)."""
    from browser.watches.watches import FOUND_SHOWN, at_word

    whole = " ".join(str(last or "").split())
    line = lead + at_word(whole, FOUND_SHOWN)
    return {"line": line, "full": lead + whole if line != lead + whole else ""}


def plural(count, word, many=None):
    return f"{count:,} {word if count == 1 else many or word + 's'}"


def tokens_text(count):
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M tokens"
    if count >= 10_000:
        return f"{count / 1000:.0f}k tokens"
    return plural(count, "token")


def task_line(day: TaskDay):
    """What one task did, in a sentence of short parts."""
    parts = []
    if day.messages:
        parts.append(plural(day.messages, "message") + " from you")
    if day.sites:
        shown = sorted(day.sites)
        parts.append(
            "visited "
            + ", ".join(shown[:3])
            + (f" and {len(shown) - 3} more" if len(shown) > 3 else "")
        )
    if day.pages_read:
        parts.append(
            "read "
            + plural(day.pages_read, "page")
            + (
                f" ({day.pages_attached} you attached)"
                if day.pages_attached and day.pages_attached < day.pages_read
                else " you attached"
                if day.pages_attached
                else ""
            )
        )
    if day.actions:
        parts.append(
            "took "
            + plural(day.actions, "action")
            + (f" ({plural(day.forms, 'form')} sent)" if day.forms else "")
        )
    if day.downloads:
        parts.append("downloaded " + plural(day.downloads, "file"))
    if day.web_lookups:
        parts.append(
            "looked things up on the web "
            + plural(day.web_lookups, "time")
            + " with its own search, outside Steed"
        )
    if day.asked_you:
        parts.append("asked you for help " + plural(day.asked_you, "time"))
    if parts:
        return "; ".join(parts)
    # Nothing in the browser: say what it was, in plain words.
    if day.turns:
        return "Replied in the chat; used nothing in the browser"
    return "Started, but nothing was sent in it"


def permissions_line(day: TaskDay):
    """What Steed asked you and what you said; what your settings allowed
    without asking; what Steed refused on its own. Each only when it
    happened."""
    lines = []
    if day.permissions_asked or day.permissions_approved or day.permissions_refused:
        parts = [f"{day.permissions_approved} allowed"]
        if day.permissions_refused:
            parts.append(f"{day.permissions_refused} refused")
        lines.append(
            f"Asked you {plural(day.permissions_asked, 'time')}: " + ", ".join(parts)
        )
    if day.permissions_auto:
        lines.append(
            f"{plural(day.permissions_auto, 'request')} allowed by your settings"
        )
    if day.permissions_blocked:
        lines.append(
            f"Steed stopped {plural(day.permissions_blocked, 'step')} it wasn't "
            "allowed to take"
        )
    return "; ".join(lines)


def usage_line(day: TaskDay):
    if not day.turns:
        return ""
    text = tokens_text(day.tokens)
    if day.turns_with_cost:
        text += f", ${day.cost_usd:.2f}" + (
            " (where reported)" if day.turns_with_cost < day.turns else ""
        )
    return text


def totals_line(days):
    if not days:
        return ""
    reads = sum(d.pages_read for d in days)
    actions = sum(d.actions for d in days)
    asked = sum(d.permissions_asked for d in days)
    refused = sum(d.permissions_refused for d in days)
    blocked = sum(d.permissions_blocked for d in days)
    tokens = sum(d.tokens for d in days)
    cost = sum(d.cost_usd for d in days)
    parts = [
        plural(len(days), "conversation or task", "conversations and tasks"),
        "read " + plural(reads, "page"),
        "took " + plural(actions, "action"),
    ]
    if asked:
        parts.append(
            f"asked you for permission {plural(asked, 'time')}"
            + (f" ({refused} refused)" if refused else "")
        )
    if blocked:
        # Steed's own refusals, not yours: said apart.
        parts.append(f"Steed stopped {plural(blocked, 'step')} it wasn't allowed")
    if tokens:
        parts.append(
            "used "
            + tokens_text(tokens)
            + (
                f" (${cost:.2f} reported)"
                if any(d.turns_with_cost for d in days)
                else ""
            )
        )
    return parts[0] + ": " + ", ".join(parts[1:]) + "."


def billed_line(day: TaskDay):
    """What a task used, with what it comes out of, as the chat's line says
    it: "58k tokens on your Claude Max plan ($0.16 at API prices)", "116k
    tokens, $0.32 on your Anthropic API key", "55k tokens (plan not
    reported)"; "" when the agent reported nothing."""
    if not day.turns:
        return ""
    text = tokens_text(day.tokens)
    cost = (
        f"${day.cost_usd:.2f}"
        + (" where reported" if day.turns_with_cost < day.turns else "")
        if day.turns_with_cost
        else ""
    )
    billed = billed_words(day.billing, day.plan)
    if day.billing in PLANS:
        return f"{text} on {billed}" + (f" ({cost} at API prices)" if cost else "")
    return (
        text
        + (f", {cost}" if cost else "")
        + (f" on {billed}" if billed else f" ({NOT_REPORTED})")
    )


def once_words(report):
    """What one quick job used (an AgentOnce report), as a chat says it:
    "Claude Code used 4,003 tokens on your Claude Max plan ($0.01 at API
    prices).", "Codex used 14k tokens (plan not reported)."."""
    total = TaskDay("", "")
    add_usage(total, report)
    return f"{total.agent or 'The agent'} used {billed_line(total)}."


def reports_line(reports):
    """Quick jobs' reports added up (a watch's looks, an automation's runs),
    as billed_line says them; "" when none reported anything."""
    total = TaskDay("", "")
    for report in reports:
        if isinstance(report, dict):
            add_usage(total, report)
    return billed_line(total)


def agents_line(days):
    """Usage per assistant, biggest first, with what it comes out of: "By
    assistant: Claude Code 45k tokens on your Claude Max plan ($0.31 at API
    prices); Codex 16k tokens (plan not reported)."."""
    totals = {}
    for day in days:
        if not day.turns:
            continue
        total = totals.setdefault(day.agent or "Other", TaskDay("", ""))
        total.input_tokens += day.input_tokens
        total.output_tokens += day.output_tokens
        total.cost_usd += day.cost_usd
        total.turns += day.turns
        total.turns_with_cost += day.turns_with_cost
        if day.billing:
            total.billing, total.plan = day.billing, day.plan
    parts = [
        f"{name} {billed_line(total)}"
        for name, total in sorted(totals.items(), key=lambda item: -item[1].tokens)
    ]
    return ("By assistant: " + "; ".join(parts) + ".") if parts else ""
