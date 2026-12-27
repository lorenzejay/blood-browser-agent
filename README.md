# blood_browser_agent (experimental)

> [!WARNING]
> **This is an experiment, not production software.** Expect breaking changes, and don't rely on it for anything important.
>
> - **Unaudited browser:** Blood Browser is an early release with no security audit. Don't open untrusted pages on a machine that holds secrets.
> - **No enforced approvals:** the agent can click, fill in and submit forms. It is told to ask first, but nothing stops it if the model doesn't. Don't give it real accounts or payment details.
> - **Lightly tested:** it has been tried on a handful of tasks, on Apple silicon only. The Linux builds are untested here.
> - **Preview framework features:** CrewAI's standalone agent project format may change.

A conversational agent that browses the web, with a small chat UI that shows what its browser sees.

![A chat: nine browser steps and a table of the cheapest book in three categories, next to the page open in the agent's browser](docs/chat.webp)

## Things to try

Both sites are made for practice, so nothing is really bought or sent to a real shop.

**Compare prices across pages.** This takes 8 to 11 steps, and the cheapest mystery is on page 2, so reading only the first page gives the wrong answer.

> I have £60 to spend on books.toscrape.com. Look through the Travel, Mystery and Science Fiction categories, including every page of each, and find the cheapest book in each one. Open each of the three to check it's in stock, then give me a table with the title, price, stock count and link, and tell me if all three fit my budget.

| Category | Cheapest book | Price | In stock |
| --- | --- | --- | --- |
| Travel | The Road to Little Dribbling | £23.21 | 3 |
| Mystery | Tastes Like Fear | £10.69 | 14 |
| Science Fiction | The Project | £10.65 | 15 |

The total is £44.55, so they fit. Three timed runs took 11 to 15 seconds, and each gave this answer, which matches the site.

**Click around and submit a form.**

> Find the cheapest hammer in stock on practicesoftwaretesting.com, a practice shop. Open it and give me its price and specs. Then use the site's contact form to ask, as Ada Lovelace (ada@example.com), if it suits framing work, and tell me what the site replies.

It should find the Thor Hammer, at $11.14 when we tried it, and send the form. Four runs all did, but the time varied widely, from 10 to 89 seconds.

**Interrupt it.** Press **Stop** partway through the book task, then **Resume**. It carries on without opening the finished pages again.

## Built with

- **[CrewAI](https://github.com/crewAIInc/crewAI)** runs the standalone conversational agent.
- **[AG-UI](https://github.com/ag-ui-protocol/ag-ui)** is the protocol between the agent and the web page.
- **[Blood Browser](https://github.com/context-dot-dev/blood-browser)** by **[Context.dev](https://context.dev)** is the headless browser.
- **[shadcn/ui](https://ui.shadcn.com)** provides the page's components, following its [AI Elements](https://ui.shadcn.com/docs/ai-elements) patterns.

The model runs on OpenRouter.

## What you need

- **A Mac with Apple silicon, or Linux** (x64 or Arm64, glibc 2.28 or newer). There is no Blood Browser build for Intel Macs or Windows. Linux is untested here.
- **[uv](https://docs.astral.sh/uv/getting-started/installation/)**, which also installs Python if you don't have version 3.10 to 3.13.
- **[Node.js](https://nodejs.org) 22.12 or newer**, to build the web page. You don't need it for the terminal.
- **An [OpenRouter API key](https://openrouter.ai/settings/keys)** with some credit. Model calls are billed to it.p

You don't need Docker, Chrome or a separate Blood Browser install. The browser (about 13 MB) is downloaded the first time the agent uses it.

## Install

```sh
git clone https://github.com/lorenzejay/blood-browser-agent.git
cd blood-browser-agent
cp .env.example .env    # then put your OpenRouter key in .env
uv sync --extra ui
(cd frontend && npm ci && npm run build)
```

`.env` is ignored by Git. Don't commit your key.

## Run the web UI

```sh
uv run --extra ui python server.py
```

Open <http://127.0.0.1:8000>. To work on the page, also run `npm run dev` in `frontend/` and open the address it prints.

**Keep it on localhost.** There is no sign-in: anyone who can reach the server can read every chat, drive the browser and spend your OpenRouter credits.

| New chat | Stopped halfway, ready to resume |
| --- | --- |
| ![The start page, with a message box and three example prompts](docs/new.webp) | ![An unfinished reply with a Resume button](docs/resume.webp) |

## Run in the terminal

```sh
uv run crewai run
uv run crewai run --inputs '{"messages":"What are the top 3 stories on Hacker News?"}'
```

## How fast is it?

Whole tasks, from sending the message to the end of the answer:

| Task | Typical time | Slowest | Of which browsing | Pages opened | Correct |
| --- | --- | --- | --- | --- | --- |
| Top 3 stories on Hacker News | **1.2 s** | 1.7 s | 0.3 s | 1 | 10/10 |
| What's new in the latest CrewAI release | **2.2 s** | 3.6 s | 0.8 s | 1 | 10/10 |
| Cheapest travel book on Books to Scrape | **3.1 s** | 4.1 s | 1.6 s | 1–3 | 10/10 |
| First book and price on each of 8 pages | **9.0 s** | 10.9 s | 3.6 s | 8 | 10/10 |

The browser alone, opening a page and returning it as Markdown, with a new browser each time so nothing is cached:

| Page | Typical time | Slowest |
| --- | --- | --- |
| example.com | 0.28 s | 0.35 s |
| news.ycombinator.com | 0.28 s | 0.36 s |
| CrewAI's GitHub releases | 0.74 s | 0.80 s |
| books.toscrape.com | 1.20 s | 1.23 s |

A browser process starts in about 7 ms.

These are medians of 10 runs, one at a time, on an M1 Pro MacBook on 27 December 2026, with the model in `agent.json`. "Correct" means the answer contained a key fact read separately from the live site: the top story's title, the version number or the prices. Four easy tasks on three sites are not a broad benchmark, and your times will vary with your connection, the site and the model provider. Sites also fail at times: in an earlier run, one load of books.toscrape.com timed out.

To measure it yourself, which spends a little OpenRouter credit:

```sh
uv run --extra ui python benchmark.py --runs 10
```

## How it works

```text
page (React, @ag-ui/client) → POST /agent → server.py → CrewAI agent → blood_browser
                            ← AG-UI events ←
```

AG-UI's own CrewAI package, `ag-ui-crewai`, supports Flows and Crews. We tried version 1.1.0 with a standalone agent: replies weren't streamed, follow-up messages failed and simultaneous chats failed. So `server.py` runs the agent with CrewAI's `stream_turn` and translates its stream into AG-UI events with the official `ag-ui-protocol` SDK.

- **Page:** `src/useThreads.ts` holds the AG-UI client and saved chats, and `src/App.tsx` lays out the chat. The example prompts are in `src/components/examples.tsx`; their images in `public/examples/` are Blood Browser screenshots. `src/components/ui/` is shadcn/ui code copied in by its CLI. Add more with `npx shadcn@latest add <name>` in `frontend/`.
- **Browser pane:** screenshots Blood Browser takes after each action, sent as an AG-UI custom event called `browser_view`. It isn't a live video, and you can't click in it. Select a step in the chat to see its screenshot.
- **Saved chats:** each chat is a folder in `.data/threads/` with its messages, its screenshots and the agent's memory, all unencrypted. Deleting a chat deletes its folder. After a restart the agent remembers the chat, but the browser starts with no page or cookies.
- **Resume:** every browser action is saved as it finishes. If a turn is stopped, fails or loses its server, **Resume** carries on from the last finished action, and the agent gets the earlier results back instead of fetching them again. The browser itself isn't saved, so after a restart it opens pages afresh, without cookies.
- **Retry:** a failed step in the latest turn has a retry button. The agent is asked to redo only that step and update its answer. That is an instruction to the model, so it may take another route to the same page.
- **Why not CrewAI checkpoints:** in 1.15.55 they resume a conversational agent from its last finished turn, not from the middle of one. `Conversation.recall` in `server.py` fills that gap by putting an interrupted turn's actions into the agent's history. It relies on `tool_messages`, an internal CrewAI field, so check it when upgrading.
- **Stop:** this ends the turn before the next model call or browser action. An action already under way still finishes. Closing the page or switching chats also stops the turn.

## Tests

```sh
uv run --extra ui pytest
```

They cover the bridge, saved chats, resuming and retries, without calling a model or opening a browser.

## The `blood_browser` tool

`tools/blood_browser.py` offers one tool with these actions: `open`, `search`, `read`, `html`, `elements`, `click`, `fill`, `select` and `press`.

- **Session:** each conversation has its own browser process, so the page and cookies last across chat turns and are not shared between conversations. A browser starts on first use.
- **Shutdown:** a browser closes after 15 idle minutes, when its agent is discarded, or when the program exits. Past 16 open browsers, the least recently used idle one closes. A closed or crashed browser is replaced on the next call, but its page and cookies are lost. For immediate cleanup, call the tool's `close()`.
- **Automatic retry:** `open` and `search` are tried once more after a dropped connection, a timeout or a browser crash. Actions that could have a side effect, such as `click`, never are.
- **Install:** it uses `BLOOD_BROWSER_BIN` if set, then `blood-browser` on `PATH`. Otherwise it downloads the pinned release (about 13 MB) to `~/.cache/blood-browser` on first use and checks its SHA-256. Builds exist for Apple silicon and for Linux x64 and Arm64 (glibc 2.28 or newer).
- **Upgrade:** change `VERSION` and the checksums in `ASSETS` together.
- **Limits:** localhost, private networks and local files are blocked, and API keys are not passed to the browser process. Blood Browser is new and has had no security audit, and some sites block it as a bot.
- **Forms:** Blood Browser refuses to type passwords, so the agent can't sign in to sites. In v0.1.3 the browser's built-in date and time inputs also stay empty when filled. The agent is told to report both instead of working around them.
- **Side effects:** the agent is told to ask before submitting forms, buying or posting. That is an instruction to the model, not an enforced approval.

## Model

`llm.model` in `agent.json` is `openrouter/deepseek/deepseek-v4.1-flash-20261017:nitro`. The `:nitro` suffix routes to the fastest providers, which cost more than the model's lowest listed price. Remove it to let OpenRouter balance price and speed.

## License

[MIT](LICENSE). The components in `frontend/src/components/ui/` are adapted from shadcn/ui, also [MIT](frontend/src/components/ui/LICENSE).
