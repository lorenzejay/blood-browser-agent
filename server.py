"""Serve the standalone agent to an AG-UI frontend.

EXPERIMENTAL. AG-UI's CrewAI integration targets Flows and Crews, not standalone
conversational Agents, so this adapts one: it runs `stream_turn` on the Agent's
Flow and translates CrewAI's stream frames into AG-UI events.

There is no authentication: anyone who can reach this server can drive the
browser and spend your API credits. Keep it on localhost.
"""

import asyncio
import base64
from collections import OrderedDict
from collections.abc import AsyncIterator, Iterable, Iterator
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import shutil
import threading
from typing import Any
import uuid

from ag_ui.core import (
    BaseEvent,
    CustomEvent,
    MessagesSnapshotEvent,
    RunAgentInput,
    RunErrorEvent,
    RunFinishedEvent,
    RunStartedEvent,
    TextMessageContentEvent,
    TextMessageEndEvent,
    TextMessageStartEvent,
    ToolCallArgsEvent,
    ToolCallEndEvent,
    ToolCallResultEvent,
    ToolCallStartEvent,
)
from ag_ui.encoder import EventEncoder
from crewai.flow.flow_context import current_flow_id
from crewai.flow.persistence import SQLiteFlowPersistence
from crewai.hooks.llm_hooks import register_before_llm_call_hook
from crewai.hooks.tool_hooks import register_before_tool_call_hook
from crewai.project import load_agent_project
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).parent
THREADS = ROOT / ".data" / "threads"
MAX_CONVERSATIONS = 16
# How long a message waits for a stopped turn's last model call to finish.
BUSY_SECONDS = 60
# What the agent is told, in place of a user message, to carry on with a turn.
RESUME = (
    "Continue my last request from where you were interrupted. The steps above are "
    "done and you still have their results, so don't repeat them. The browser may "
    "have restarted: open a page again before reading more of it or interacting."
)
RETRY = (
    "Retry this browser step, which failed: {step}. If it can't work as written, use "
    "another browser action on the same page. If it fails again, say why instead of "
    "trying other sites. The browser may be on another page now. You still have the "
    "results of the other steps, so don't repeat them. Then finish or update your "
    "answer."
)
CUT_OFF = (
    "Interrupted. It may or may not have taken effect, so check before repeating "
    "anything with a real-world effect."
)
BLOCKED = "Tool execution blocked by hook."

log = logging.getLogger("uvicorn.error")
load_dotenv(ROOT / ".env")


def _load_agent() -> Any:
    loaded = load_agent_project(ROOT)
    return getattr(loaded, "agent", loaded)


class Thread:
    """A saved chat, in its own folder so that deleting it leaves nothing behind.

    thread.json is what the UI shows. agent.db is CrewAI's own saved state, which
    gives the Agent its memory of the chat back after a restart. views/ holds a
    screenshot per browser action.

    thread.json is saved after every browser action. Its "open_turn" is set while a
    turn runs, so one that is still there afterwards marks a turn to resume.
    """

    def __init__(self, thread_id: str) -> None:
        self.id = str(uuid.UUID(thread_id))  # Also a folder name: only UUIDs.
        self.folder = THREADS / self.id
        self.file = self.folder / "thread.json"
        self.data: dict[str, Any] = {"title": "", "messages": [], "views": []}
        if self.file.exists():
            self.data = json.loads(self.file.read_text(encoding="utf-8"))

    @property
    def exists(self) -> bool:
        return self.file.exists()

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.data["updated"] = datetime.now(timezone.utc).isoformat()
        partial = self.file.with_suffix(".tmp")
        partial.write_text(json.dumps(self.data), encoding="utf-8")
        partial.replace(self.file)

    @property
    def open_turn(self) -> dict[str, Any] | None:
        return self.data.get("open_turn")

    def add_user_message(self, message_id: str, text: str) -> None:
        self.data["title"] = self.data["title"] or " ".join(text.split())[:80]
        self._add(id=message_id, role="user", content=text)

    def call_arguments(self, tool_call_id: str) -> str | None:
        for message in self.data["messages"]:
            for call in message.get("toolCalls", []):
                if call["id"] == tool_call_id:
                    return call["function"]["arguments"]
        return None

    def steps_since(self, start: int) -> tuple[list[dict[str, Any]], str]:
        """The browser actions from a message on, as model messages, and the text
        after the last one."""
        messages = self.data["messages"][start:]
        results = {m["toolCallId"]: m["content"] for m in messages if m["role"] == "tool"}
        steps: list[dict[str, Any]] = []
        text = ""
        for message in messages:
            if message["role"] != "assistant":
                continue
            text += message.get("content") or ""
            for call in message.get("toolCalls", []):
                steps.append(
                    {"role": "assistant", "content": text or None, "tool_calls": [call]}
                )
                steps.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "name": call["function"]["name"],
                        "content": results.get(call["id"], CUT_OFF),
                    }
                )
                text = ""
        return steps, text

    def add_view(self, tool_call_id: str, view: dict[str, str]) -> dict[str, str]:
        """Save a screenshot and return the view with its URL in place of the image."""
        name = f"{uuid.UUID(tool_call_id)}.png"
        (self.folder / "views").mkdir(parents=True, exist_ok=True)
        (self.folder / "views" / name).write_bytes(base64.b64decode(view["image"]))
        saved = {
            "toolCallId": tool_call_id,
            "url": view["url"],
            "title": view["title"],
            "image": f"/threads/{self.id}/views/{name}",
        }
        self.data["views"].append(saved)
        return saved

    def record(self, event: BaseEvent) -> None:
        """Keep the messages as the frontend builds them from the same events."""
        if isinstance(event, TextMessageStartEvent):
            self._add(id=event.message_id, role="assistant", content="")
        elif isinstance(event, TextMessageContentEvent):
            self._message(event.message_id)["content"] += event.delta
        elif isinstance(event, ToolCallStartEvent):
            message_id = event.parent_message_id or event.tool_call_id
            message = self._message(message_id)
            if message is None:
                message = self._add(id=message_id, role="assistant")
            message.setdefault("toolCalls", []).append(
                {
                    "id": event.tool_call_id,
                    "type": "function",
                    "function": {"name": event.tool_call_name, "arguments": ""},
                }
            )
        elif isinstance(event, ToolCallArgsEvent):
            for message in reversed(self.data["messages"]):
                for call in message.get("toolCalls", []):
                    if call["id"] == event.tool_call_id:
                        call["function"]["arguments"] += event.delta
                        return
        elif isinstance(event, ToolCallResultEvent):
            self._add(
                id=event.message_id,
                role="tool",
                content=event.content,
                toolCallId=event.tool_call_id,
            )
            self.save()

    def _add(self, **message: Any) -> dict[str, Any]:
        self.data["messages"].append(message)
        return message

    def _message(self, message_id: str) -> Any:
        return next(
            (m for m in reversed(self.data["messages"]) if m["id"] == message_id), None
        )


class Conversation:
    """A running Thread. CrewAI binds an Agent to one session, so each has its own."""

    def __init__(self, thread_id: str) -> None:
        self.thread = Thread(thread_id)
        self.thread_id = thread_id
        self.agent = _load_agent()
        self.thread.folder.mkdir(parents=True, exist_ok=True)
        self.memory = SQLiteFlowPersistence(str(self.thread.folder / "agent.db"))
        # Loads the saved state at the start of each turn. finish() writes it, as an
        # Agent's Flow doesn't save its own.
        self.agent.as_flow().install_persistence(self.memory)
        self.browser = next(
            tool for tool in self.agent.tools if tool.name == "blood_browser"
        )
        self.turn = threading.Lock()
        self.stopped = threading.Event()

    def begin(self, prompt: str, message_id: str | None = None) -> None:
        """Open a turn. Without a message ID, the prompt isn't shown in the chat."""
        self.recall()
        state = self.memory.load_state(self.thread_id) or {}
        if message_id is not None:
            self.thread.add_user_message(message_id, prompt)
        self.thread.data["open_turn"] = {
            "prompt": prompt,
            # Where the turn starts, in the Agent's messages and in the chat's.
            "agent_start": len(state.get("messages", [])),
            "start": len(self.thread.data["messages"]),
        }
        self.thread.save()

    def recall(self) -> None:
        """Give the Agent back what it did in a turn that didn't finish.

        CrewAI saves a conversation once per turn, so an interrupted turn's steps
        exist only in thread.json. They go into the Agent's history the way CrewAI
        keeps a finished turn's: as tool messages on its reply.
        """
        turn = self.thread.open_turn
        if turn is None:
            return
        steps, text = self.thread.steps_since(turn["start"])
        state = self.memory.load_state(self.thread_id) or {"id": self.thread_id}
        state["messages"] = [
            *state.get("messages", [])[: turn["agent_start"]],
            {"role": "user", "content": turn["prompt"]},
            {
                "role": "assistant",
                "content": f"{text}\n\n(Interrupted before I finished.)".strip(),
                "metadata": {"tool_messages": steps} if steps else {},
            },
        ]
        self.memory.save_state(self.thread_id, "interrupted", state)

    def finish(self) -> None:
        state = self.agent.as_flow().state
        self.memory.save_state(self.thread_id, "turn", state)
        self.thread.data["open_turn"] = None
        self.thread.save()

    def close(self) -> None:
        self.browser.close()


_conversations: OrderedDict[str, Conversation] = OrderedDict()
_conversations_lock = threading.Lock()


def _conversation(thread_id: str, *, create: bool) -> Conversation | None:
    with _conversations_lock:
        conversation = _conversations.pop(thread_id, None)
        if conversation is None:
            if not create:
                return None
            conversation = Conversation(thread_id)
        _conversations[thread_id] = conversation
        for old_id, old in list(_conversations.items())[:-1]:
            if len(_conversations) <= MAX_CONVERSATIONS:
                break
            if not old.turn.locked():
                del _conversations[old_id]
                old.close()
        return conversation


def _continue(_context: Any) -> bool | None:
    """End a turn the user has stopped, before its next model call or action."""
    with _conversations_lock:
        conversation = _conversations.get(current_flow_id.get() or "")
    if conversation is not None and conversation.stopped.is_set():
        return False
    return None


register_before_tool_call_hook(_continue)
register_before_llm_call_hook(_continue)


def translate(frames: Iterable[Any]) -> Iterator[BaseEvent]:
    """Turn CrewAI stream frames into AG-UI message and tool call events."""
    text_id: str | None = None  # The message being streamed.
    parent_id: str | None = None  # The last message, which owns the calls after it.
    for frame in frames:
        data = frame.data
        if frame.type == "llm_stream_chunk":
            # Tool call arguments stream here too; tool_usage_started has them whole.
            if not data.get("agent_id") or data.get("tool_call") or not data["chunk"]:
                continue
            if text_id is None:
                text_id = parent_id = str(uuid.uuid4())
                yield TextMessageStartEvent(message_id=text_id, role="assistant")
            yield TextMessageContentEvent(message_id=text_id, delta=data["chunk"])
        elif frame.type in ("llm_call_completed", "llm_call_failed"):
            if text_id is not None:
                yield TextMessageEndEvent(message_id=text_id)
                text_id = None
        elif frame.type == "tool_usage_started":
            args = data["tool_args"]
            if isinstance(args, dict):
                args = json.dumps({k: v for k, v in args.items() if v is not None})
            yield ToolCallStartEvent(
                tool_call_id=frame.id,
                tool_call_name=data["tool_name"],
                parent_message_id=parent_id,
            )
            yield ToolCallArgsEvent(tool_call_id=frame.id, delta=args)
            yield ToolCallEndEvent(tool_call_id=frame.id)
        elif frame.type in ("tool_usage_finished", "tool_usage_error"):
            started_id = data.get("started_event_id")
            if started_id is None:
                continue
            output = data.get("output", data.get("error"))
            yield ToolCallResultEvent(
                message_id=str(uuid.uuid4()),
                tool_call_id=started_id,
                content=str(output),
                role="tool",
            )
    if text_id is not None:
        yield TextMessageEndEvent(message_id=text_id)


def _run_turn(conversation: Conversation, message: str) -> Iterator[BaseEvent]:
    """Run one agent turn, adding a view of the browser after each action."""
    session = conversation.agent.as_flow().stream_turn(
        message, session_id=conversation.thread_id
    )
    replied = False
    for event in translate(session):
        if isinstance(event, ToolCallResultEvent) and event.content.startswith(BLOCKED):
            continue  # Stopped before it ran, so it has no result.
        yield event
        if isinstance(event, TextMessageContentEvent):
            replied = True
        elif isinstance(event, ToolCallResultEvent):
            replied = False
            if conversation.stopped.is_set():
                continue
            if view := conversation.browser.view(conversation.thread_id):
                saved = conversation.thread.add_view(event.tool_call_id, view)
                yield CustomEvent(name="browser_view", value=saved)
    # A model that doesn't stream still has its reply in the result.
    if not replied and (text := getattr(session.result, "raw", "")):
        message_id = str(uuid.uuid4())
        yield TextMessageStartEvent(message_id=message_id, role="assistant")
        yield TextMessageContentEvent(message_id=message_id, delta=text)
        yield TextMessageEndEvent(message_id=message_id)


def _user_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(part.text for part in content if part.type == "text")


async def _events(run: RunAgentInput) -> AsyncIterator[BaseEvent]:
    yield RunStartedEvent(thread_id=run.thread_id, run_id=run.run_id)

    def error(message: str, code: str) -> RunErrorEvent:
        return RunErrorEvent(message=message, code=code)

    # The UI can carry on with a turn instead of sending a message.
    props = run.forwarded_props if isinstance(run.forwarded_props, dict) else {}
    resume = props.get("resume") is True
    retry = props.get("retry")
    text = ""
    if not resume and retry is None:
        if not run.messages or run.messages[-1].role != "user":
            yield error("The last message must be from the user.", "INVALID_INPUT")
            return
        text = _user_text(run.messages[-1].content).strip()
        if not text:
            yield error("The message is empty.", "INVALID_INPUT")
            return
    try:
        saved = Thread(run.thread_id).exists
    except ValueError:
        yield error("The thread ID must be a UUID.", "INVALID_INPUT")
        return
    # The server holds the history, not the client's copy of it.
    follow_up = not text or any(m.role == "assistant" for m in run.messages)
    conversation = await asyncio.to_thread(
        _conversation, run.thread_id, create=saved or not follow_up
    )
    if conversation is None:
        yield error(
            "This chat was deleted. Start a new one.",
            "UNKNOWN_THREAD",
        )
        return
    if not await asyncio.to_thread(conversation.turn.acquire, True, BUSY_SECONDS):
        yield error("The previous turn is still finishing. Try again soon.", "BUSY")
        return

    loop = asyncio.get_running_loop()
    events: asyncio.Queue[BaseEvent | None] = asyncio.Queue()
    conversation.stopped.clear()

    def publish(event: BaseEvent | None) -> None:
        try:
            loop.call_soon_threadsafe(events.put_nowait, event)
        except RuntimeError:  # The server shut down during the turn.
            pass

    def work() -> None:
        # Runs to the end even if the client leaves: CrewAI can't abort a model
        # call, and an unfinished turn would leave the Agent unusable.
        thread = conversation.thread
        run_finished = RunFinishedEvent(thread_id=run.thread_id, run_id=run.run_id)
        prompt = text
        try:
            if resume or retry is not None:
                # The page may have missed the end of a turn it was cut off from.
                publish(MessagesSnapshotEvent(messages=thread.data["messages"]))
            if resume:
                if thread.open_turn is None:
                    publish(run_finished)
                    return
                prompt = RESUME
                conversation.recall()
            elif retry is not None:
                step = thread.call_arguments(str(retry))
                if step is None:
                    publish(error("That step isn't in this chat.", "INVALID_INPUT"))
                    return
                prompt = RETRY.format(step=step)
                conversation.begin(prompt)
            else:
                conversation.begin(text, run.messages[-1].id)
            for event in _run_turn(conversation, prompt):
                thread.record(event)
                publish(event)
            conversation.finish()
            publish(run_finished)
        except Exception as failure:
            thread.save()  # Its turn stays open, to be resumed.
            if conversation.stopped.is_set():
                return
            log.exception("Turn failed in thread %s", run.thread_id)
            publish(
                error(
                    f"The agent failed ({type(failure).__name__}). "
                    "See the server log for details.",
                    "AGENT_ERROR",
                )
            )
        finally:
            conversation.turn.release()
            publish(None)

    finished = False
    threading.Thread(target=work, daemon=True).start()
    try:
        while (event := await events.get()) is not None:
            yield event
        finished = True
    finally:
        if not finished:  # The user pressed Stop or closed the page.
            conversation.stopped.set()


app = FastAPI(title="Blood Browser agent (experimental)")
# Stops other websites reaching this server through DNS rebinding.
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)


@app.post("/agent")
async def run_agent(run: RunAgentInput) -> StreamingResponse:
    encoder = EventEncoder()

    async def stream() -> AsyncIterator[str]:
        events = _events(run)
        try:
            async for event in events:
                yield encoder.encode(event)
        finally:
            await events.aclose()

    return StreamingResponse(stream(), media_type=encoder.get_content_type())


@app.get("/threads")
def list_threads() -> list[dict[str, str]]:
    threads = []
    for file in THREADS.glob("*/thread.json"):
        data = json.loads(file.read_text(encoding="utf-8"))
        threads.append(
            {"id": file.parent.name, "title": data["title"], "updated": data["updated"]}
        )
    return sorted(threads, key=lambda thread: thread["updated"], reverse=True)


def _saved_thread(thread_id: uuid.UUID) -> Thread:
    thread = Thread(str(thread_id))
    if not thread.exists:
        raise HTTPException(404, "No such chat")
    return thread


@app.get("/threads/{thread_id}")
def get_thread(thread_id: uuid.UUID) -> dict[str, Any]:
    thread = _saved_thread(thread_id)
    return {
        "messages": thread.data["messages"],
        "views": thread.data["views"],
        "unfinished": thread.open_turn is not None,
    }


@app.get("/threads/{thread_id}/views/{view_id}.png")
def get_view(thread_id: uuid.UUID, view_id: uuid.UUID) -> FileResponse:
    file = THREADS / str(thread_id) / "views" / f"{view_id}.png"
    if not file.exists():
        raise HTTPException(404, "No such view")
    return FileResponse(file, headers={"Cache-Control": "private, max-age=31536000"})


@app.delete("/threads/{thread_id}", status_code=204)
def delete_thread(thread_id: uuid.UUID) -> None:
    thread = _saved_thread(thread_id)
    with _conversations_lock:
        conversation = _conversations.get(thread.id)
        if conversation is not None:
            if not conversation.turn.acquire(blocking=False):
                raise HTTPException(409, "This chat is still running")
            del _conversations[thread.id]
            conversation.close()
        shutil.rmtree(thread.folder)


@app.get("/info")
def info() -> dict[str, str]:
    """What the UI shows about the agent."""
    return {"model": _load_agent().llm.model}


if (ROOT / "frontend" / "dist").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "frontend" / "dist", html=True))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))
