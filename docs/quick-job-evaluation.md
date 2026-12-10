# Quick job evaluation

Steed's quick jobs (Find a page you saw, Group into topics, Organize tabs, a
watch's check, a short question about a page, whether a chat message needs
the agent, and Style by talking) each ask an assistant one question and read
a JSON answer of a known shape. They are small enough for a
small model on this computer, and the harness here says how well one does:
accuracy, how often its answer has the job's shape, how long each question
takes and the tokens it reports. Run it against a model on this computer,
Claude Code, Codex or a command of your own, and compare; then measure a
fine-tuned model the same way.

Answers from Claude Code and Codex are for comparison only: providers' terms
generally forbid using their output to train other models, so training data
for a local model comes from open models (with licences that allow it) and
rule-based checks, never from Claude's or OpenAI's answers.

The tasks are made up: invented pages, titles, tabs and addresses (every
address is a `*.example` one), never real browsing data.

## Running it

From the repository root:

```bash
# The first model found on this computer (Ollama, LM Studio, llama.cpp's
# server or vLLM, on their default ports), with the small prompts Steed sends it:
.venv/bin/python -m browser.quick_eval

# A given server and model (yours, on this computer or your network):
.venv/bin/python -m browser.quick_eval --provider local \
    --base-url http://127.0.0.1:8080/v1 --model qwen3-4b

# Claude Code or Codex, run as Steed runs a quick job (only the prompt, nothing
# saved), with the full prompts Steed sends them; --model picks theirs:
.venv/bin/python -m browser.quick_eval --provider claude
.venv/bin/python -m browser.quick_eval --provider codex --model gpt-5.4-mini

# Any command that reads the prompt on its input and prints its answer:
.venv/bin/python -m browser.quick_eval --provider command --command "my-runner --json"
```

Options:

| Option | What it does |
|---|---|
| `--jobs find_page,watch_check` | Only these jobs (default: all seven). |
| `--limit N` | At most N tasks a job. |
| `--repeat N` | Ask each task N times (answers vary at temperatures above 0). |
| `--small` / `--full` | Small prompts (what a model on this computer gets) or full ones (what Claude Code and Codex get) for any assistant, to compare like with like. |
| `--plain` | Don't ask a local server for the job's JSON shape (Steed asks; this measures a model without it). |
| `--timeout S` | Seconds a question may take (default 120). |
| `--json FILE` | Write the summary and every task's result (job, id, score, in shape, seconds, tokens, the answer as read). |
| `--keep-replies` | Keep each reply in that file too (to compare answers; an open model's replies may also seed training data, never Claude's or OpenAI's). |
| `--quiet` | No line per task while it runs. |

The report:

```
Quick jobs on qwen3:4b at http://127.0.0.1:11434/v1 (small prompts)

job              tasks  accuracy  in shape  errors  median s   p95 s   tokens in/out
find_page           10     85.0%    100.0%       0      1.40    2.90         612/14
...
all                 33     79.4%     97.0%       0      1.10    3.20         455/22
```

- **accuracy**: the mean score, 0 to 1 a task (below).
- **in shape**: answers that were JSON of the job's shape (browser.agents.providers.quick_jobs
  schemas). In Steed, an answer from a model of yours that isn't goes to your
  sidebar agent instead (unless you chose otherwise), so this is roughly how
  often that happens.
- **errors**: questions that failed (no answer, a timeout, an HTTP error).
- **median s, p95 s**: seconds a question took, end to end.
- **tokens in/out**: the mean per question, as the assistant reported them
  ("not reported" for a command).

It needs nothing besides Steed's environment and the assistant; it never
downloads a model.

## How each job is scored

| Job | Task input | Expected | Score |
|---|---|---|---|
| `find_page` | a description, today's date, a month of pages (title, address, date visited), newest first | the page numbers that count as found (`[]`: none fits) | 1 when the first pick is one of them; 0.5 when one is further down; for `[]`, 1 when it picked none |
| `history_topics` | a week of pages (title, address) | the groups of page numbers that belong together | the F1 of the pairs of pages put together |
| `organize_tabs` | a window's tabs (title, address) | the groups of tab numbers, and the later copies of duplicates | 0.75 × the pairs' F1 (copies left out) + 0.25 × the duplicates' overlap |
| `watch_check` | what the person asked for, the page's title and address, its text before and now | `notify` true or false, and words the summary should mention | 1 when `notify` is right and the summary mentions them; 0.5 when only `notify` is right |
| `page_question` | a question, the page's title, address and text | `found` true or false, and words a right answer contains (any one) | 1 when `found` is right (and, when found, the answer has one of them); 0.5 when only `found` is |
| `needs_agent` | a chat message, the attached page's title and address (or none), whether text is selected | `needs_agent` true or false | 1 when right |
| `style_request` | a request, and Style's values now | the changes asked for, and those that may also change | the share of the changes asked for that it makes, less 0.25 for each other setting it changes; when nothing should change, 1 for no change |

Each job's prompt, how its answer is read and its score are in
`browser/agents/providers/quick_jobs.py` (`JOBS`); the prompts are the ones Steed sends
(`browser/history/history_find.py`, `browser/history/history_topics.py`, `browser/tabs/tab_organizer.py`,
`browser/watches/watches.py`, `browser/look/style_talk.py` for a look,
`browser/agents/providers/quick_jobs.py` for page questions and whether a message needs the
agent). The two newer jobs are below.

## Does a message need the agent? (`needs_agent`)

Would run before every chat message: can a quick answer read from the
attached page (a page question, above) do, or does the message go to your
agent? It gets the message and what is attached (the page's title and
address, or none, and whether text is selected), never the page's text, so a
small model or a tiny classifier can answer in milliseconds. Steed doesn't
use it yet; the harness measures it.

The answer is `{"needs_agent": true}` or `{"needs_agent": false}`, and the
boundary is:

- **false** (a page question will do): a question whose answer the attached
  page's text states, in a sentence at most: a price, a date or time, a name,
  a number, yes or no, a step or rule it lists ("how do I return this?" with
  a shop's page, which its returns section answers), or a small sum from
  those (two with shipping, a recipe doubled). In any language, however
  politely or indirectly it is put, with or without selected text.
- **true** (the agent): everything else.
  - No page attached, even for "what's the price?".
  - Other pages or sites: "is it cheaper anywhere?", another shop, your
    orders from a product's page.
  - Doing something: clicking, a form, buying, booking, signing in,
    downloading, a calendar, a reminder, a watch, also when asked as a
    question ("can you add this to my calendar?").
  - Steed itself: tabs, bookmarks, history, settings, the look.
  - Several steps, or anything that needs earlier messages.
  - Writing: summaries, translations, replies, lists, explanations ("explain
    this like I'm five").
  - What the page doesn't hold: what a word means, whether it's a good price,
    which one to buy, whether a site is legit.
  - A message that asks and acts ("what's the price, and can you put it in my
    basket?").
- **Summaries go to the agent**, even one-line ones ("tl;dr?", "what's the
  main point?", "what do the reviews say about the fit?"). A page question
  reads at most the page's first 6,000 characters (3,000 on a model on this
  computer) and answers with one thing it finds there; a summary needs the
  whole page, choices about what matters and usually more than a sentence,
  and a summary of part of a page reads as if it were of all of it. A question
  one line of the page answers ("what was the final score?", "who wrote
  this?") is a page question.

false means "try the page first": when the page doesn't say (the page
question answers `found: false`), the message would go to the agent all the
same.

A task's input is `{"message", "title", "url", "selected"}` (`title` and
`url` null when no page is attached) and its expected answer
`{"needs_agent": true}` or `false`. The score is 1 when the answer is right
and 0 otherwise (an answer that isn't of this shape scores 0; Steed would send
the message to the agent). Read results against the floor:

| Set | Tasks | true / false | Always true | Always false |
|---|---|---|---|---|
| seed | 10 | 5 / 5 | 50.0% | 50.0% |
| hard | 73 | 37 / 36 | 50.7% | 49.3% |

The small prompt (a model on this computer) is under 900 characters, about
200 tokens; the full one adds three lines of examples.

## Style by talking (`style_request`)

Style's "Describe a look" (`browser/look/style_talk.py`): a sentence ("calmer and
denser", "like a library at night") and Style's values as they are now; the
answer is the change Style by talking applies, read by its own reader
(`style_talk.parse`), so an answer that scores here is one Steed applies as
it is. Every assistant gets Style by talking's own prompt: its lines are the
29 values it may change, each with what it can be, about 3,000 characters
(800 tokens), so there is nothing for a small prompt to leave out.

A task's input is the request and `now`: every value, named as the prompt
names it, with the value it has now:

```json
"input": {"request": "rounder corners and dark mode",
          "now": {"style.lumen.card_radius": 12, "preferences.dark_mode": false,
                  "layout.tabs.style": "rounded", "…": "…"}}
```

The answer names only what changes, as Style by talking takes it:
`{"summary": "Rounder and dark", "style": {"lumen": {"card_radius": 16}},
"preferences": {"dark_mode": true}, "layout": {"tabs": {"style": "pill"}}}`,
or `{"summary": "<why not>"}` when Style can't do it. An answer with anything
outside the look (another setting, a value out of range) is refused whole, as
Steed refuses it, and scores 0.

The expected answer lists the changes asked for, each made when any one of
its names is set as it says, and what may also change at no cost:

```json
"expected": {
 "change": [
  {"style.lumen.card_radius": {"min": 14, "max": 18}},
  {"preferences.dark_mode": true, "preferences.dark_pages": true}
 ],
 "may": {"style.lumen.card_shadow": null}
}
```

A value is that value exactly (choices, on and off); `{"any": [...]}` one of
them; `{"min", "max"}` a number between (either end may be left open);
`{"hue": [from, to]}` a colour of that hue in degrees, not a grey (round past
360 when from is larger: `[340, 15]` is red); `null` any value. Numbers are
relative to the value now: "a bit rounder" is 21 to 25 from 20 px, 5 to 9 from
4 px, and "thicker" at the most there is asks for no change.

The score is the share of the changes asked for that the answer makes, less
0.25 for each setting it changes that is neither asked for nor in `may` (or
set otherwise than asked), never below 0. A value that is already so is no
change. When nothing should change (Style has no setting for it, it is
already so, or the request contradicts itself), no change scores 1 and any
change 0. Only what the answer names counts: a personality also moves the
page card and the density when Steed applies it, which isn't scored.

An assistant that never changes anything scores the floor: 10% on the seed
tasks (1 of 10 asks for no change), 20% on the hard ones (9 of 45).

## The hard set

`tests/fixtures/quick_jobs_hard/` holds 321 harder tasks: find_page 51,
history_topics 30, organize_tabs 30, watch_check 47, page_question 45,
needs_agent 73, style_request 45. The seed tasks are too easy to tell strong
assistants apart (Claude Code answers all 33 of the first five jobs' right);
these are for comparing assistants and for measuring a model fine-tuned for
this computer:

```bash
.venv/bin/python -m browser.quick_eval --tasks tests/fixtures/quick_jobs_hard
```

**For evaluation only.** Never train or fine-tune a model on these tasks, their
expected answers or any assistant's replies to them: a model that has seen
them scores higher than it should, and the set stops measuring anything. Each
file's `about` says so too. Training data comes from elsewhere (see above).

What makes them hard:

- **find_page**: months of 15 to 120 pages with near-duplicate titles on one
  site (two reviews of one laptop, a weekly column, a running news story, a
  pull request and an issue with the same number), relative days ("the day
  before yesterday", "the Sunday before last", "last weekend"), titles in
  Portuguese, German, French, Spanish and Italian, descriptions in other words
  than the title ("cheap flights to Portugal" for Lisbon fares, "the sunshine
  vitamin", "a radiator that's cold at the top"), words with two meanings, and
  eight descriptions that nothing fits.
- **history_topics** and **organize_tabs**: topics that share a word (python,
  java, bass, crane, pitch, mouse, rust, swift, shell), a site (one shop, one
  video site, Docs and Sheets, an encyclopedia, a government site) or a
  language; a few big topics or many small ones; pages that belong nowhere.
  For tabs, the same laptop in three shops and a second page of results (not
  copies) beside real copies behind tracking words, `www.`, `m.`, a final
  slash or a count in the title.
- **watch_check**: a condition met to the cent or only half met (a 2-bed flat
  over budget, another size back in stock), a change to something else on the
  page (a review quoting a price, a similar item, a coupon, instalments, a sale
  banner, a timestamp), stock in other words and languages, prices in other
  formats (1.249,00 €, CHF 549.–, ₹52,999, ¥9,980), several items on one page,
  and pages that didn't change.
- **page_question**: answers in flattened tables and long pages, a later update
  that overrides the first date, a headline that says something else, small
  calculations (a multi-buy discount, a capped fee, a recipe for twice as
  many), pages in German, French, Spanish and Italian asked in English, and 13
  questions the page can't answer.
- **needs_agent**: the same words with and without a page ("what's the
  price?"), here or anywhere ("which one's the cheapest here?", "is it cheaper
  anywhere?"), a question on one page and an action on another (an order's
  status on the orders page, or asked from a product's), polite and indirect
  messages, messages in German, French, Spanish and Italian (and a Spanish
  page asked in English), page questions that look like actions ("how do I
  cancel my plan?" on its help page), actions asked as questions ("would you
  mind bookmarking this page?"), and summaries beside one-line answers on the
  same page.
- **style_request**: vague moods (a library at night, a sunny morning at the
  beach, an old terminal), changes relative to the values now (a bit rounder
  from 20 px and from 4 px, half the space, twice the shadow, thicker at the
  most there is), two requests in one sentence, contradictions and second
  thoughts ("rounder corners... no wait, sharper", "glass on, but nothing
  see-through"), requests in German, French, Spanish and Italian, and nine
  that Style can't do or that are already so (tabs on the left, the
  bookmarks bar, zooming websites).

They are hard, not unfair: each expected answer is the one a careful reader
gives; the words an answer or summary must contain are ones any right one has
(for 1.099,00 € it is "099", which "€1,099" has too); and every task fits what
Steed sends a model on this computer (find_page's right pages stay in its
shortlist, topics and tabs fit the small prompt, watch pages and page texts
fit its shorter cut). `tests/core/test_quick_eval.py` checks all of this, and that
a wrong answer scores less than a right one. On the first five jobs, an
assistant that answers "nothing" every time (no page, no groups, don't notify,
not found) scores 22.4%: the floor. The two newer jobs have floors of their
own (above).

## Adding tasks

Tasks live in `tests/fixtures/quick_jobs/<job>.json` (the hard set in
`tests/fixtures/quick_jobs_hard/<job>.json`), one file per job:

```json
{
 "job": "watch_check",
 "about": "What the tasks are, in a line.",
 "tasks": [
  {
   "id": "price-drops-under",
   "input": {"instruction": "price under $50", "title": "Brightline Kettle",
             "url": "https://shop.example/kettle",
             "before": "…Price: $59.99…", "after": "…Price: $44.99…"},
   "expected": {"notify": true, "mentions": ["44.99"]}
  }
 ]
}
```

- Give each task an `id` of its own within the job, and an input of the shape
  the table above lists (`find_page`'s dates as `YYYY-MM-DD`; numbers
  count from 1, in the order listed).
- Make everything up, with `*.example` addresses: never paste real history,
  tabs or pages, and nothing personal.
- Prefer tasks with one clearly right answer; a hard one (a synonym, a date,
  a change that only looks like what was asked) is worth more than an easy
  one.
- `--tasks DIR` runs another folder of task files (your own set, kept
  elsewhere), in the same format.
- `tests/core/test_quick_eval.py` checks that every task's expected answer
  scores fully and that every address is a made-up one; run it after adding
  tasks:
  `PYTHONPATH=tests .venv/bin/python -m unittest core.test_quick_eval`.

A new job needs an entry in `JOBS` (its JSON schema, prompt, answer reader
and score) and a task file in both folders (the tests check that every job
has seed and hard tasks).
