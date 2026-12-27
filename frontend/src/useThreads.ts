import { HttpAgent, type Message } from "@ag-ui/client";
import { useCallback, useEffect, useRef, useState } from "react";

/** The page after one browser action, sent as an AG-UI custom event. */
export interface BrowserView {
  toolCallId: string;
  url: string;
  title: string;
  image: string;
}

export interface ThreadSummary {
  id: string;
  title: string;
}

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

function threadFromUrl(): string {
  const id = location.hash.slice(1);
  return UUID.test(id) ? id : crypto.randomUUID();
}

/** The saved threads, and an AG-UI agent for the open one. Its ID is in the URL. */
export function useThreads() {
  const [threadId, setThreadId] = useState(threadFromUrl);
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const agent = useRef<HttpAgent>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [views, setViews] = useState<BrowserView[]>([]);
  const [loading, setLoading] = useState(() => location.hash.slice(1) === threadId);
  const [running, setRunning] = useState(false);
  const [unfinished, setUnfinished] = useState(false);
  const [error, setError] = useState<string>();

  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/threads");
      if (response.ok) setThreads(await response.json());
    } catch {
      setError("Can't reach the agent. Is server.py running?");
    }
  }, []);

  useEffect(() => {
    void refresh();
    const follow = () => setThreadId(threadFromUrl());
    addEventListener("hashchange", follow);
    return () => removeEventListener("hashchange", follow);
  }, [refresh]);

  useEffect(() => {
    let open = true;
    const current = new HttpAgent({ url: "/agent", threadId });
    agent.current = current;
    const { unsubscribe } = current.subscribe({
      onMessagesChanged: ({ messages }) => setMessages([...messages]),
      onCustomEvent: ({ event }) => {
        if (event.name === "browser_view")
          setViews((all) => [...all, event.value as BrowserView]);
      },
      onRunStartedEvent: () => setUnfinished(true),
      onRunFinishedEvent: () => setUnfinished(false),
      onRunErrorEvent: ({ event }) => {
        if (event.code === "INVALID_INPUT" || event.code === "UNKNOWN_THREAD") setUnfinished(false);
        // Stop aborts the request, which the client also reports as a run error.
        if (event.code !== "abort") setError(event.message);
      },
    });
    const close = () => {
      open = false;
      unsubscribe();
      current.abortRun();
    };
    setMessages([]);
    setViews([]);
    setRunning(false);
    setUnfinished(false);
    setError(undefined);
    if (location.hash.slice(1) !== threadId) {
      setLoading(false); // A new chat: nothing is saved yet.
      return close;
    }
    setLoading(true);
    fetch(`/threads/${threadId}`)
      .then((response) => (response.ok ? response.json() : undefined))
      .then((saved) => {
        if (!open || !saved) return;
        current.setMessages(saved.messages);
        setMessages(saved.messages);
        setViews(saved.views);
        setUnfinished(saved.unfinished);
      })
      .catch(() => {})
      .finally(() => open && setLoading(false));
    return close;
  }, [threadId]);

  /** Send a message, or carry on with the last turn without one. */
  async function run(next: { content: string } | { resume: true } | { retry: string }) {
    const current = agent.current;
    if (!current || current.isRunning) return;
    history.replaceState(null, "", `#${threadId}`);
    setError(undefined);
    setRunning(true);
    const message = "content" in next;
    if (message)
      current.addMessage({ id: crypto.randomUUID(), role: "user", content: next.content });
    try {
      await current.runAgent({
        abortController: new AbortController(),
        forwardedProps: message ? {} : next,
      });
    } catch (failure) {
      const stopped = failure instanceof Error && failure.name === "AbortError";
      if (!stopped && agent.current === current)
        setError((shown) => shown ?? "Can't reach the agent. Is server.py running?");
    } finally {
      if (agent.current === current) setRunning(false);
      void refresh();
    }
  }

  function start() {
    history.replaceState(null, "", location.pathname);
    setThreadId(crypto.randomUUID());
  }

  async function remove(id: string) {
    const response = await fetch(`/threads/${id}`, { method: "DELETE" });
    if (response.status === 409) return setError("Stop this chat before deleting it.");
    if (id === threadId) start();
    void refresh();
  }

  return {
    threadId,
    threads,
    messages,
    views,
    loading,
    running,
    /** The last turn was stopped, failed or lost its server, and can be resumed. */
    unfinished,
    error,
    send: (content: string) => run({ content }),
    resume: () => run({ resume: true }),
    /** Run one failed browser step again, then finish the answer. */
    retry: (toolCallId: string) => run({ retry: toolCallId }),
    stop: () => agent.current?.abortRun(),
    start,
    remove,
  };
}
