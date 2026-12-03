# Quick job evaluation

Steed's quick jobs (Find a page you saw, Group into topics, Organize tabs, a
watch's check, a short question about a page) each ask an assistant one
question and read a JSON answer of a known shape. They are small enough for a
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
| `--jobs find_page,watch_check` | Only these jobs (default: all five). |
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
- **in shape**: answers that were JSON of the job's shape (services.quick_jobs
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

Each job's prompt, how its answer is read and its score are in
`services/quick_jobs.py` (`JOBS`); the prompts are the ones Steed sends
(`ui/history_find.py`, `ui/history_topics.py`, `ui/tab_organizer.py`,
`services/watches.py`, `services/quick_jobs.py` for page questions).

## The hard set

`tests/fixtures/quick_jobs_hard/` holds 203 harder tasks: find_page 51,
history_topics 30, organize_tabs 30, watch_check 47, page_question 45. The
seed tasks are too easy to tell strong assistants apart (Claude Code answers
all 33 right); these are for comparing assistants and for measuring a model
fine-tuned for this computer:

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

They are hard, not unfair: each expected answer is the one a careful reader
gives; the words an answer or summary must contain are ones any right one has
(for 1.099,00 € it is "099", which "€1,099" has too); and every task fits what
Steed sends a model on this computer (find_page's right pages stay in its
shortlist, topics and tabs fit the small prompt, watch pages and page texts
fit its shorter cut). `tests/test_quick_eval.py` checks all of this, and that
a wrong answer scores less than a right one. An assistant that answers
"nothing" every time (no page, no groups, don't notify, not found) scores
22.4%: the floor.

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
- `tests/test_quick_eval.py` checks that every task's expected answer
  scores fully and that every address is a made-up one; run it after adding
  tasks:
  `PYTHONPATH=tests .venv/bin/python -m unittest test_quick_eval`.

A new job needs an entry in `JOBS` (its JSON schema, prompt, answer reader
and score) and a task file.
