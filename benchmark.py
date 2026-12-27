"""Times the browser on its own, then whole agent tasks. Prints Markdown tables.

    uv run --extra ui python benchmark.py [--runs 5] [--browser-only]

It opens live sites and the agent tasks spend OpenRouter credits. Chats go to a
temporary folder, not to your saved ones. Answers are checked against the sites.
"""

import argparse
from collections.abc import Callable
from contextlib import redirect_stdout
from html import unescape
import json
import os
from pathlib import Path
import re
import statistics
import tempfile
import time
from typing import Any
import urllib.request
import uuid

from ag_ui.core import TextMessageContentEvent

import server
from tools.blood_browser import PAGE_BYTES, _Session

PAGES = [
    "https://example.com",
    "https://news.ycombinator.com",
    "https://books.toscrape.com",
    "https://github.com/crewAIInc/crewAI/releases",
]
BOOKS = "https://books.toscrape.com/catalogue"


def fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "benchmark"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode()


def travel_prices() -> list[str]:
    page = fetch(f"{BOOKS}/category/books/travel_2/index.html")
    prices = re.findall(r"£([\d.]+)", page)
    return [min(prices, key=float)]


def first_prices() -> list[str]:
    pages = (fetch(f"{BOOKS}/page-{n}.html") for n in range(1, 9))
    return [re.search(r"£([\d.]+)", page)[1] for page in pages]


def top_story() -> list[str]:
    title = re.search(r'class="titleline"><a[^>]*>(.*?)</a>', fetch(PAGES[1]))[1]
    return [unescape(title)]


def latest_release() -> list[str]:
    url = "https://api.github.com/repos/crewAIInc/crewAI/releases/latest"
    return [json.loads(fetch(url))["tag_name"]]


# What to ask, and how to look up text that a right answer must contain.
TASKS: list[tuple[str, Callable[[], list[str]]]] = [
    ("What are the top 3 stories on Hacker News?", top_story),
    ("Find the cheapest travel book on Books to Scrape", travel_prices),
    ("What's new in the latest CrewAI release on GitHub?", latest_release),
    (
        "List the first book and its price on each of the first 8 pages of "
        "https://books.toscrape.com. Open the pages one at a time.",
        first_prices,
    ),
]


def spread(values: list[float], digits: int = 2) -> str:
    middle, low, high = statistics.median(values), min(values), max(values)
    return f"{middle:.{digits}f} s ({low:.{digits}f}–{high:.{digits}f})"


def time_browser(runs: int) -> None:
    """Open each page in a new browser, so nothing is cached."""
    starts: list[float] = []
    rows = []
    for url in PAGES:
        opens = []
        for _ in range(runs):
            began = time.perf_counter()
            session = _Session()
            try:
                started = time.perf_counter()
                opened, _ = session.call("goto", url=url)
                read, _ = session.call("markdown", limit=PAGE_BYTES)
                if opened and read:
                    opens.append(time.perf_counter() - started)
            finally:
                session.close()
            starts.append(started - began)
        timing = spread(opens) if opens else "failed"
        site = url.removeprefix("https://")
        rows.append(f"| {site} | {timing} | {len(opens)}/{runs} |")
    print(f"\nBrowser start: {spread(starts, 3)}, {len(starts)} starts\n")
    print("| Page | Open and read | Loaded |\n| --- | --- | --- |", *rows, sep="\n", flush=True)


def record_calls(tool: Any, calls: list[float]) -> None:
    """Note how long each browser action takes. CrewAI loads its own tool class."""
    # Always wrap the original, as conversations may share the class.
    browse = getattr(type(tool)._run, "original", type(tool)._run)

    def timed(*args: Any, **kwargs: Any) -> str:
        began = time.perf_counter()
        try:
            return browse(*args, **kwargs)
        finally:
            calls.append(time.perf_counter() - began)

    timed.original = browse
    type(tool)._run = timed


def time_agent(runs: int) -> None:
    print("\n| Task | Total | In the browser | Browser steps | Correct |")
    print("| --- | --- | --- | --- | --- |", flush=True)
    for task, expected in TASKS:
        totals, browsing, steps, correct = [], [], [], 0
        for _ in range(runs):
            wanted = expected()
            calls: list[float] = []
            conversation = server.Conversation(str(uuid.uuid4()))
            record_calls(conversation.browser, calls)
            began = time.perf_counter()
            # CrewAI prints its progress; only the tables should reach stdout.
            with open(os.devnull, "w") as quiet, redirect_stdout(quiet):
                answer = "".join(
                    event.delta
                    for event in server._run_turn(conversation, task)
                    if isinstance(event, TextMessageContentEvent)
                )
            totals.append(time.perf_counter() - began)
            conversation.close()
            browsing.append(sum(calls))
            steps.append(len(calls))
            correct += bool(calls) and all(text in answer for text in wanted)
        count = f"{min(steps)}–{max(steps)}" if len(set(steps)) > 1 else str(steps[0])
        print(
            f"| {task} | {spread(totals, 1)} | {spread(browsing, 1)} | {count} "
            f"| {correct}/{runs} |",
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--browser-only", action="store_true")
    options = parser.parse_args()
    time_browser(options.runs)
    if not options.browser_only:
        with tempfile.TemporaryDirectory() as folder:
            server.THREADS = Path(folder)
            time_agent(options.runs)
