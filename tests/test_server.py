"""Offline tests for the CrewAI to AG-UI bridge. No model or browser is used."""

import base64
import json
from types import SimpleNamespace as NS
import uuid

from fastapi.testclient import TestClient
import pytest

import server

CALL = str(uuid.uuid4())
VIEW = {"url": "u", "title": "t", "image": base64.b64encode(b"png").decode()}


def thread_id(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, name))


def frame(type: str, id: str = "f", **data):
    return NS(id=id, type=type, data=data)


def chunk(text: str, **data):
    return frame("llm_stream_chunk", chunk=text, **{"agent_id": "a", **data})


TURN = [
    chunk("Opening"),
    chunk('{"act', tool_call={"id": "x"}),
    frame("llm_call_completed"),
    frame(
        "tool_usage_started",
        id=CALL,
        tool_name="blood_browser",
        tool_args={"action": "open", "url": "https://example.com", "ref": None},
    ),
    frame("tool_usage_finished", started_event_id=CALL, output="page"),
    chunk("not public", agent_id=None),
    chunk("Do"),
    chunk("ne"),
    frame("llm_call_completed"),
]


def test_translate_keeps_order_and_links_calls_to_messages():
    events = list(server.translate(TURN))
    assert [e.type.value for e in events] == [
        "TEXT_MESSAGE_START",
        "TEXT_MESSAGE_CONTENT",
        "TEXT_MESSAGE_END",
        "TOOL_CALL_START",
        "TOOL_CALL_ARGS",
        "TOOL_CALL_END",
        "TOOL_CALL_RESULT",
        "TEXT_MESSAGE_START",
        "TEXT_MESSAGE_CONTENT",
        "TEXT_MESSAGE_CONTENT",
        "TEXT_MESSAGE_END",
    ]
    assert events[3].parent_message_id == events[0].message_id
    assert json.loads(events[4].delta) == {
        "action": "open",
        "url": "https://example.com",
    }
    assert events[6].tool_call_id == events[3].tool_call_id


class FakeSession(list):
    result = NS(raw="Whole reply")


class FakeConversation(server.Conversation):
    frames: list = TURN
    states: dict = {}  # What CrewAI would keep in agent.db, by thread.
    prompts: list = []

    def __init__(self, thread_id):
        self.thread = server.Thread(thread_id)
        self.thread_id = thread_id
        self.turn = server.threading.Lock()
        self.stopped = server.threading.Event()
        self.memory = NS(
            load_state=self.states.get,
            save_state=lambda key, _step, state: self.states.update({key: state}),
        )
        self.browser = NS(view=lambda _id: VIEW, close=lambda: None)

        def stream_turn(message, session_id):
            self.prompts.append(message)
            return FakeSession(self.frames)

        flow = NS(stream_turn=stream_turn, state={"messages": ["finished turn"]})
        self.agent = NS(as_flow=lambda: flow)


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "THREADS", tmp_path)
    monkeypatch.setattr(server, "Conversation", FakeConversation)
    monkeypatch.setattr(server, "_conversations", server.OrderedDict())
    monkeypatch.setattr(FakeConversation, "states", {})
    monkeypatch.setattr(FakeConversation, "prompts", [])
    return TestClient(server.app)


@pytest.fixture
def send(client):
    def send(*messages, thread="t", **props):
        body = {
            "threadId": thread_id(thread),
            "runId": "r",
            "state": {},
            "messages": [
                {"id": str(i), "role": role, "content": content}
                for i, (role, content) in enumerate(messages)
            ],
            "tools": [],
            "context": [],
            "forwardedProps": props,
        }
        response = client.post("/agent", json=body)
        assert response.status_code == 200
        return [
            json.loads(line[5:])
            for line in response.text.splitlines()
            if line.startswith("data:")
        ]

    return send


def test_run_streams_the_reply_and_the_browser_view(send):
    events = send(("user", "hi"))
    types = [e["type"] for e in events]
    assert (types[0], types[-1]) == ("RUN_STARTED", "RUN_FINISHED")
    assert types[types.index("TOOL_CALL_RESULT") + 1] == "CUSTOM"
    text = [e["delta"] for e in events if e["type"] == "TEXT_MESSAGE_CONTENT"]
    assert text == ["Opening", "Do", "ne"]


def test_unstreamed_reply_is_still_sent(send, monkeypatch):
    monkeypatch.setattr(FakeConversation, "frames", [])
    deltas = [e.get("delta") for e in send(("user", "hi"))]
    assert "Whole reply" in deltas


def test_failure_becomes_a_run_error_and_frees_the_thread(send, monkeypatch):
    monkeypatch.setattr(FakeConversation, "frames", [frame("llm_stream_chunk", agent_id="a")])
    assert send(("user", "hi"))[-1]["code"] == "AGENT_ERROR"
    monkeypatch.setattr(FakeConversation, "frames", TURN)
    assert send(("user", "hi"))[-1]["type"] == "RUN_FINISHED"


def test_unknown_thread_and_empty_message_are_refused(send):
    lost = send(("user", "hi"), ("assistant", "hello"), ("user", "more"))
    assert lost[-1]["code"] == "UNKNOWN_THREAD"
    assert send(("user", "  "))[-1]["code"] == "INVALID_INPUT"


def test_old_conversations_are_closed(send, monkeypatch):
    monkeypatch.setattr(server, "MAX_CONVERSATIONS", 2)
    for thread in "abc":
        send(("user", "hi"), thread=thread)
    assert list(server._conversations) == [thread_id("b"), thread_id("c")]


def test_stop_ends_the_turn():
    key = thread_id("s")
    conversation = FakeConversation(key)
    server._conversations[key] = conversation
    token = server.current_flow_id.set(key)
    try:
        assert server._continue(None) is None
        conversation.stopped.set()
        assert server._continue(None) is False
    finally:
        server.current_flow_id.reset(token)
        del server._conversations[key]


def test_threads_survive_a_restart_and_can_be_deleted(send, client):
    streamed = send(("user", "find  a book"))
    assert FakeConversation.states == {thread_id("t"): {"messages": ["finished turn"]}}
    server._conversations.clear()  # As after a restart.
    key = thread_id("t")
    assert [(t["id"], t["title"]) for t in client.get("/threads").json()] == [
        (key, "find a book")
    ]
    saved = client.get(f"/threads/{key}").json()
    assert [m["role"] for m in saved["messages"]] == [
        "user",
        "assistant",
        "tool",
        "assistant",
    ]
    assert saved["messages"][1]["toolCalls"][0]["id"] == CALL
    assert saved["messages"][3]["content"] == "Done"
    assert saved["views"] == [e["value"] for e in streamed if e["type"] == "CUSTOM"]
    assert client.get(saved["views"][0]["image"]).content == b"png"

    follow_up = send(("user", "a"), ("assistant", "b"), ("user", "c"))
    assert follow_up[-1]["type"] == "RUN_FINISHED"

    with server._conversations[key].turn:
        assert client.delete(f"/threads/{key}").status_code == 409
    assert client.delete(f"/threads/{key}").status_code == 204
    assert client.get("/threads").json() == []
    assert not (server.THREADS / key).exists()


def test_thread_ids_cannot_escape_the_folder(client):
    with pytest.raises(ValueError):
        server.Thread("../../etc")
    assert client.delete("/threads/..%2F..%2Fetc").status_code in (404, 405, 422)


def test_other_hosts_are_refused():
    client = TestClient(server.app)
    assert client.get("/info", headers={"host": "evil.example"}).status_code == 400


BROKEN = [*TURN[:5], frame("llm_stream_chunk", agent_id="a")]  # Fails after one step.


def test_resume_gives_the_agent_its_finished_steps(send, client, monkeypatch):
    key = thread_id("t")
    send(("user", "first"))
    monkeypatch.setattr(FakeConversation, "frames", BROKEN)
    assert send(("user", "second"))[-1]["code"] == "AGENT_ERROR"
    assert client.get(f"/threads/{key}").json()["unfinished"]
    server._conversations.clear()  # As after a crash.

    # Resuming twice must not repeat or lose anything.
    for frames, last in ((BROKEN, "RUN_ERROR"), (TURN, "RUN_FINISHED")):
        monkeypatch.setattr(FakeConversation, "frames", frames)
        given = {}
        monkeypatch.setattr(
            FakeConversation,
            "prompts",
            NS(append=lambda prompt: given.update(FakeConversation.states[key], prompt=prompt)),
        )
        events = send(resume=True)
        assert [events[1]["type"], events[-1]["type"]] == ["MESSAGES_SNAPSHOT", last]
        assert given["prompt"] == server.RESUME
        finished, question, partial = given["messages"]
        assert finished == "finished turn"
        assert question == {"role": "user", "content": "second"}
        steps = partial["metadata"]["tool_messages"]
        assert steps[0]["content"] == "Opening"
        assert steps[0]["tool_calls"][0]["id"] == steps[1]["tool_call_id"] == CALL
        assert steps[1]["content"] == "page"
    assert len(steps) == 4  # One from each broken run.
    assert not client.get(f"/threads/{key}").json()["unfinished"]
    assert [e["type"] for e in send(resume=True)][1:] == ["MESSAGES_SNAPSHOT", "RUN_FINISHED"]


def test_a_new_message_after_a_broken_turn_keeps_its_steps(send, monkeypatch):
    monkeypatch.setattr(FakeConversation, "frames", BROKEN)
    send(("user", "first"))
    send(("user", "first"), ("assistant", "x"), ("user", "second"))
    messages = FakeConversation.states[thread_id("t")]["messages"]
    assert [m["content"] for m in messages if m["role"] == "user"] == ["first"]
    assert server.Thread(thread_id("t")).open_turn["agent_start"] == 2


def test_an_action_cut_off_or_blocked_by_stop_has_no_result(send, monkeypatch):
    blocked = frame("tool_usage_finished", started_event_id=CALL, output=server.BLOCKED)
    monkeypatch.setattr(FakeConversation, "frames", [*TURN[:4], blocked, BROKEN[-1]])
    assert "TOOL_CALL_RESULT" not in [e["type"] for e in send(("user", "hi"))]
    steps, _text = server.Thread(thread_id("t")).steps_since(1)
    assert steps[1]["content"] == server.CUT_OFF


def test_retry_asks_for_one_step(send):
    send(("user", "hi"))
    assert send(retry=CALL)[-1]["type"] == "RUN_FINISHED"
    assert "https://example.com" in FakeConversation.prompts[-1]
    roles = [m["role"] for m in server.Thread(thread_id("t")).data["messages"]]
    assert roles.count("user") == 1  # The instruction isn't shown as a message.
    assert send(retry="nope")[-1]["code"] == "INVALID_INPUT"
