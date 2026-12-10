"""Measure Steed's quick jobs on any assistant, with made-up tasks.

    .venv/bin/python -m browser.quick_eval --provider local
    .venv/bin/python -m browser.quick_eval --provider local \
        --base-url http://127.0.0.1:8080/v1 --model qwen3-4b
    .venv/bin/python -m browser.quick_eval --provider claude --jobs find_page
    .venv/bin/python -m browser.quick_eval --provider codex --json codex.json

Each task (tests/fixtures/quick_jobs/<job>.json: made-up pages, titles and
tabs, never real browsing data) is asked with the prompt Steed itself sends
(browser.agents.providers.quick_jobs.JOBS), its answer read as Steed reads it and scored
against the expected answer. The report gives each job's accuracy, how often
the answer had the job's JSON shape, the time each question took and the
tokens the assistant reported. --json keeps every task's result (and, with
--keep-replies, the replies) to compare models or to fine-tune one.
docs/quick-job-evaluation.md says how to run it and how to add tasks.
"""

import argparse
import json
import os
import shlex
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

TASKS = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "quick_jobs"
PROVIDERS = ("local", "claude", "codex", "command")


def load_tasks(folder=TASKS, jobs=None):
    """{job: [task]} from <folder>/<job>.json files ({"job", "tasks": [{"id",
    "input", "expected"}]}), checked against the jobs Steed has."""
    from browser.agents.providers.quick_jobs import JOBS

    found = {}
    for path in sorted(Path(folder).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        job = data.get("job")
        if job not in JOBS:
            raise ValueError(f"{path.name}: no quick job called {job!r}")
        if jobs and job not in jobs:
            continue
        for task in data.get("tasks", []):
            if not {"id", "input", "expected"} <= set(task):
                raise ValueError(f"{path.name}: each task has id, input, expected")
        found.setdefault(job, []).extend(data.get("tasks", []))
    if jobs:
        missing = set(jobs) - set(found)
        if missing:
            raise ValueError("No tasks for " + ", ".join(sorted(missing)))
    return found


class Asker:
    """Asks one assistant one question: (reply text, input tokens, output
    tokens), the tokens None when it doesn't say."""

    small = False
    name = "assistant"

    def ask(self, prompt, schema):
        raise NotImplementedError


class LocalAsker(Asker):
    """An OpenAI-compatible server (Ollama, llama.cpp's server, LM Studio,
    vLLM, or your own endpoint), asked as Steed asks a model of yours."""

    small = True

    def __init__(self, base_url, model, timeout=120, structured=True):
        from browser.agents.providers import local_models

        self.entry = local_models.entry(
            local_models.key(local_models.clean_endpoint(base_url), model)
        )
        if self.entry is None:
            raise ValueError("Give a server address and a model name.")
        self.name = f"{model} at {self.entry['base_url']}"
        self.timeout = timeout
        self.structured = structured
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def ask(self, prompt, schema):
        from browser.agents.providers import local_models

        body = local_models.chat_body(self.entry, prompt, schema, self.structured)
        try:
            value = self._post(body)
        except urllib.error.HTTPError as error:
            if error.code not in (400, 422) or "response_format" not in body:
                raise
            # A server that can't shape its answers: asked plainly, as Steed does.
            value = self._post(
                local_models.chat_body(self.entry, prompt, schema, False)
            )
        spent = local_models.usage_of(value) or (None, None)
        return local_models.answer_text(value), *spent

    def _post(self, body):
        request = urllib.request.Request(
            self.entry["base_url"] + "/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with self.opener.open(request, timeout=self.timeout) as response:
            return json.loads(response.read(4 * 1024 * 1024))


class AgentAsker(Asker):
    """Claude Code or Codex, run as Steed runs a quick job (only the prompt:
    no tools, skills, MCP servers or memory; nothing saved)."""

    def __init__(self, kind, model=None, timeout=180):
        from browser.agents.providers import agent_once

        command = agent_once.agent_commands()[kind]
        if model:
            command = (
                [*command[:-1], "-m", model, command[-1]]
                if kind == "codex"
                else [*command, "--model", model]
            )
        self.command = agent_once.without_saving(command)
        self.kind = kind
        self.name = agent_once.NAMES[kind] + (f" ({model})" if model else "")
        self.timeout = timeout

    def ask(self, prompt, schema):
        from browser.agents.providers import agent_once

        done = subprocess.run(
            self.command,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=self.timeout,
            cwd=agent_once.helper_folder(),
            env={**os.environ, **agent_once.QUICK_ENVIRONMENT},
        )
        if done.returncode != 0:
            lines = [line for line in done.stderr.splitlines() if line.strip()]
            raise RuntimeError(lines[-1][:200] if lines else f"exit {done.returncode}")
        text, report = agent_once.read_reply(self.kind, done.stdout)
        if report is None:
            return text, None, None
        return text, report["input_tokens"], report["output_tokens"]


class CommandAsker(Asker):
    """Any command that reads the prompt on its input and prints its answer
    (bring your own runner)."""

    def __init__(self, command, timeout=180):
        self.command = shlex.split(command)
        if not self.command:
            raise ValueError("Give the command to run.")
        self.name = self.command[0]
        self.timeout = timeout

    def ask(self, prompt, schema):
        done = subprocess.run(
            self.command,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )
        if done.returncode != 0:
            raise RuntimeError(f"exit {done.returncode}")
        return done.stdout, None, None


def run(asker, tasks, repeat=1, small=None, keep_replies=False, progress=None):
    """Every task asked repeat times: [{job, id, score, in_shape, seconds,
    input_tokens, output_tokens, error?, answer, reply?}]."""
    from browser.agents.providers.quick_jobs import JOBS, fits

    small = asker.small if small is None else small
    results = []
    for job_key, job_tasks in tasks.items():
        job = JOBS[job_key]
        for task in job_tasks:
            for _ in range(repeat):
                prompt = job.prompt(task["input"], small)
                started = time.monotonic()
                result = {"job": job_key, "id": task["id"]}
                try:
                    reply, spent_in, spent_out = asker.ask(prompt, job.schema)
                except (OSError, RuntimeError, ValueError, KeyError, IndexError,
                        subprocess.SubprocessError) as error:  # fmt: skip
                    reply, spent_in, spent_out = "", None, None
                    result["error"] = str(error)[:200] or type(error).__name__
                result["seconds"] = round(time.monotonic() - started, 3)
                answer = job.answer(reply, task["input"]) if reply else None
                result.update(
                    score=round(job.score(answer, task["expected"]), 3),
                    in_shape=bool(reply) and fits(reply, job.schema),
                    input_tokens=spent_in,
                    output_tokens=spent_out,
                    answer=answer,
                )
                if keep_replies:
                    result["reply"] = reply
                results.append(result)
                if progress is not None:
                    progress(result)
    return results


def nearest(values, share):
    """The value share of the way up (nearest rank)."""
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, round(share * len(ordered)) - 1))]


def summary(results):
    """{job (and "all"): {tasks, accuracy, in_shape, errors, median_seconds,
    p95_seconds, input_tokens, output_tokens}} (tokens: the mean per task
    where reported, else None)."""
    groups = {}
    for result in results:
        groups.setdefault(result["job"], []).append(result)
    groups["all"] = list(results)
    table = {}
    for name, rows in groups.items():
        if not rows:
            continue
        seconds = [r["seconds"] for r in rows]
        tokens = {}
        for kind in ("input_tokens", "output_tokens"):
            told = [r[kind] for r in rows if isinstance(r.get(kind), int)]
            tokens[kind] = round(statistics.mean(told)) if told else None
        table[name] = {
            "tasks": len(rows),
            "accuracy": round(statistics.mean(r["score"] for r in rows), 4),
            "in_shape": round(sum(r["in_shape"] for r in rows) / len(rows), 4),
            "errors": sum(1 for r in rows if r.get("error")),
            "median_seconds": round(statistics.median(seconds), 3),
            "p95_seconds": round(nearest(seconds, 0.95), 3),
            **tokens,
        }
    return table


def report(name, table, small):
    """The summary as a table to read."""
    lines = [
        f"Quick jobs on {name} ({'small' if small else 'full'} prompts)",
        "",
        f"{'job':<16}{'tasks':>6}{'accuracy':>10}{'in shape':>10}{'errors':>8}"
        f"{'median s':>10}{'p95 s':>8}{'tokens in/out':>16}",
    ]
    for job, row in table.items():
        told = (
            f"{row['input_tokens']}/{row['output_tokens']}"
            if row["input_tokens"] is not None
            else "not reported"
        )
        lines.append(
            f"{job:<16}{row['tasks']:>6}{row['accuracy']:>10.1%}{row['in_shape']:>10.1%}"
            f"{row['errors']:>8}{row['median_seconds']:>10.2f}{row['p95_seconds']:>8.2f}"
            f"{told:>16}"
        )
    return "\n".join(lines)


def asker_for(options):
    if options.provider == "local":
        from browser.agents.providers import local_models

        base_url, model = options.base_url, options.model
        if not base_url:
            found = local_models.look_now()
            servers = [s for s in found if not model or model in s["models"]]
            if not servers:
                raise ValueError(
                    "No model found on this computer: start Ollama, LM Studio, "
                    "llama.cpp's server or vLLM, or give --base-url and --model."
                )
            base_url, model = servers[0]["base_url"], model or servers[0]["models"][0]
        if not model:
            raise ValueError("Give --model with --base-url.")
        return LocalAsker(base_url, model, options.timeout, not options.plain)
    if options.provider in ("claude", "codex"):
        return AgentAsker(options.provider, options.model, options.timeout)
    if not options.command:
        raise ValueError("Give --command with --provider command.")
    return CommandAsker(options.command, options.timeout)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m browser.quick_eval",
        description="Measure Steed's quick jobs on an assistant with made-up tasks.",
    )
    parser.add_argument("--provider", choices=PROVIDERS, default="local")
    parser.add_argument("--base-url", help="an OpenAI-compatible API address")
    parser.add_argument("--model", help="the model (local), or the agent's model")
    parser.add_argument("--command", help="with --provider command: what to run")
    parser.add_argument("--jobs", help="comma-separated jobs (default: all)")
    parser.add_argument("--tasks", default=str(TASKS), help="the tasks' folder")
    parser.add_argument("--limit", type=int, help="at most this many tasks a job")
    parser.add_argument("--repeat", type=int, default=1, help="ask each task N times")
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--small", action="store_true", help="small prompts for all")
    size.add_argument("--full", action="store_true", help="full prompts for all")
    parser.add_argument(
        "--plain", action="store_true", help="don't ask a local server for the shape"
    )
    parser.add_argument("--timeout", type=float, default=120, help="seconds a task")
    parser.add_argument("--json", help="write every result to this file")
    parser.add_argument("--keep-replies", action="store_true")
    parser.add_argument("--quiet", action="store_true", help="no line per task")
    options = parser.parse_args(argv)
    try:
        jobs = [j.strip() for j in options.jobs.split(",")] if options.jobs else None
        tasks = load_tasks(options.tasks, jobs)
        if options.limit:
            tasks = {job: rows[: options.limit] for job, rows in tasks.items()}
        asker = asker_for(options)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    small = True if options.small else False if options.full else asker.small

    def progress(result):
        if not options.quiet:
            said = f" ({result['error']})" if result.get("error") else ""
            print(
                f"{result['job']}/{result['id']}: {result['score']:.2f} in "
                f"{result['seconds']:.1f}s{said}",
                file=sys.stderr,
            )

    results = run(asker, tasks, options.repeat, small, options.keep_replies, progress)
    table = summary(results)
    print(report(asker.name, table, small))
    if options.json:
        Path(options.json).write_text(
            json.dumps(
                {
                    "assistant": asker.name,
                    "small_prompts": small,
                    "summary": table,
                    "results": results,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
