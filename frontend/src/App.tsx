import type { Message as AgentMessage, ToolCall } from "@ag-ui/client";
import { ArrowUpIcon, SquareIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { BrowserPane } from "@/components/browser-pane";
import { Examples } from "@/components/examples";
import { Markdown } from "@/components/markdown";
import { Steps } from "@/components/steps";
import { ThreadList } from "@/components/thread-list";
import { Bubble, BubbleContent } from "@/components/ui/bubble";
import { Button } from "@/components/ui/button";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupTextarea,
} from "@/components/ui/input-group";
import { Message, MessageContent } from "@/components/ui/message";
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "@/components/ui/message-scroller";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { TraceLine, TraceTitle } from "@/components/ui/trace";
import { cn } from "cn";
import { useThreads } from "./useThreads";

/** Text the agent wrote, or browser actions it took in a row. */
type Block = { id: string; text: string } | { id: string; calls: ToolCall[] };
type Turn = { id: string; question?: string; blocks: Block[] };

function toTurns(messages: AgentMessage[]): Turn[] {
  const turns: Turn[] = [];
  for (const message of messages) {
    if (message.role === "user") {
      turns.push({ id: message.id, question: String(message.content), blocks: [] });
    } else if (message.role === "assistant") {
      if (!turns.length) turns.push({ id: `${message.id}-turn`, blocks: [] });
      const { blocks } = turns.at(-1)!;
      if (typeof message.content === "string" && message.content.trim())
        blocks.push({ id: message.id, text: message.content });
      if (message.toolCalls?.length) {
        const previous = blocks.at(-1);
        if (previous && "calls" in previous) previous.calls.push(...message.toolCalls);
        else blocks.push({ id: message.toolCalls[0].id, calls: [...message.toolCalls] });
      }
    }
  }
  return turns;
}

export function App() {
  const chat = useThreads();
  const { threadId, messages, views, loading, running, error } = chat;
  const [draft, setDraft] = useState("");
  const [picked, setPicked] = useState<string>();
  const [model, setModel] = useState<string>();
  const form = useRef<HTMLFormElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    fetch("/info")
      .then((response) => response.json())
      .then((info) => setModel(info.model))
      .catch(() => {});
  }, []);

  useEffect(() => setPicked(undefined), [threadId]);

  const latest = views.at(-1);
  const view = views.find((v) => v.toolCallId === picked) ?? latest;
  const seen = new Set(views.map((v) => v.toolCallId));
  const results = new Map(
    messages.flatMap((m) =>
      m.role === "tool" ? [[m.toolCallId, String(m.content)] as const] : [],
    ),
  );
  const turns = toTurns(messages);
  const empty = !loading && turns.length === 0;
  const canSend = Boolean(draft.trim()) && !running && !loading;

  useEffect(() => {
    // Not on touch screens, where it would open the keyboard.
    if (matchMedia("(pointer: fine)").matches) input.current?.focus();
  }, [threadId, empty]);

  function submit(text: string) {
    if (!text.trim() || running || loading) return;
    setPicked(undefined);
    setDraft("");
    void chat.send(text.trim());
  }

  return (
    <SidebarProvider className="h-svh">
      <ThreadList
        threads={chat.threads}
        threadId={threadId}
        onStart={chat.start}
        onRemove={(id) => void chat.remove(id)}
      />
      <SidebarInset className="min-h-0 min-w-0 overflow-hidden lg:flex-row">
        <section aria-label="Chat" className="flex min-h-0 min-w-0 flex-1 flex-col">
          <header className="flex items-center justify-between gap-4 p-3 text-xs text-muted-foreground">
            <SidebarTrigger />
            <span className="truncate">Experimental{model && ` · ${model}`}</span>
          </header>

          {/* A new chat centers the message box; it moves down once there are messages. */}
          <div className={cn("flex min-h-0 flex-1 flex-col", empty && "overflow-y-auto")}>
            {empty ? (
              <div className="mx-auto flex w-full max-w-2xl flex-[2_0_auto] flex-col justify-end gap-2 px-4 pt-4 pb-2">
                <h1 className="text-3xl font-semibold tracking-tight">What should I look up?</h1>
                <p className="text-sm text-pretty text-muted-foreground">
                  I open real pages in a headless browser and show you each one. This is an
                  experiment, so don't give me passwords or payment details.
                </p>
              </div>
            ) : (
              <div className="min-h-0 flex-1">
                {!loading && (
                  <MessageScrollerProvider
                    key={threadId}
                    autoScroll
                    defaultScrollPosition="last-anchor"
                  >
                    <MessageScroller>
                      <MessageScrollerViewport>
                        <MessageScrollerContent
                          aria-busy={running}
                          className="mx-auto w-full max-w-2xl gap-6 px-4 py-4"
                        >
                          {turns.flatMap((turn) => {
                            const current = running && turn === turns.at(-1);
                            return [
                              turn.question !== undefined && (
                                <MessageScrollerItem key={turn.id} messageId={turn.id} scrollAnchor>
                                  <Message align="end">
                                    <MessageContent>
                                      <Bubble align="end" variant="muted">
                                        <BubbleContent className="whitespace-pre-wrap">
                                          {turn.question}
                                        </BubbleContent>
                                      </Bubble>
                                    </MessageContent>
                                  </Message>
                                </MessageScrollerItem>
                              ),
                              (turn.blocks.length > 0 || current) && (
                                <MessageScrollerItem
                                  key={`${turn.id}-reply`}
                                  messageId={`${turn.id}-reply`}
                                >
                                  <Message>
                                    <MessageContent className="gap-4">
                                      {turn.blocks.map((block) =>
                                        "text" in block ? (
                                          <Markdown key={block.id}>{block.text}</Markdown>
                                        ) : (
                                          <Steps
                                            key={block.id}
                                            calls={block.calls}
                                            results={results}
                                            active={current && block === turn.blocks.at(-1)}
                                            seen={seen}
                                            shown={view?.toolCallId}
                                            onShow={setPicked}
                                            onRetry={
                                              !running && turn === turns.at(-1)
                                                ? (id) => {
                                                    setPicked(undefined);
                                                    void chat.retry(id);
                                                  }
                                                : undefined
                                            }
                                          />
                                        ),
                                      )}
                                      {current && turn.blocks.length === 0 && (
                                        <TraceLine status="running">
                                          <TraceTitle>Thinking</TraceTitle>
                                        </TraceLine>
                                      )}
                                    </MessageContent>
                                  </Message>
                                </MessageScrollerItem>
                              ),
                            ];
                          })}
                        </MessageScrollerContent>
                      </MessageScrollerViewport>
                      <MessageScrollerButton />
                    </MessageScroller>
                  </MessageScrollerProvider>
                )}
              </div>
            )}

            <div className="mx-auto flex w-full max-w-2xl shrink-0 flex-col gap-3 px-4 pt-4">
              {error && (
                <p role="alert" className="text-sm text-destructive">
                  {error}
                </p>
              )}
              {chat.unfinished && !running && (
                <div className="flex items-center justify-between gap-4 text-sm text-muted-foreground">
                  <p>This reply didn't finish. The completed steps are saved.</p>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setPicked(undefined);
                      void chat.resume();
                    }}
                  >
                    Resume
                  </Button>
                </div>
              )}
              <form
                ref={form}
                onSubmit={(event) => {
                  event.preventDefault();
                  submit(draft);
                }}
              >
                <InputGroup className="border-border bg-card shadow-sm ring-0!">
                  <InputGroupTextarea
                    ref={input}
                    id="message"
                    aria-label="Message"
                    placeholder={empty ? "Ask about anything on the web" : "Message the agent"}
                    className="max-h-40 min-h-10"
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    onKeyDown={(event) => {
                      if (
                        event.key === "Enter" &&
                        !event.shiftKey &&
                        !event.nativeEvent.isComposing
                      ) {
                        event.preventDefault();
                        form.current?.requestSubmit();
                      }
                    }}
                  />
                  <InputGroupAddon align="block-end">
                    {running ? (
                      <InputGroupButton
                        key="stop"
                        variant="default"
                        size="icon-sm"
                        className="ml-auto"
                        aria-label="Stop"
                        onClick={chat.stop}
                      >
                        <SquareIcon className="fill-current" />
                      </InputGroupButton>
                    ) : (
                      <InputGroupButton
                        key="send"
                        type="submit"
                        variant="default"
                        size="icon-sm"
                        className="ml-auto"
                        aria-label="Send"
                        disabled={!canSend}
                      >
                        <ArrowUpIcon />
                      </InputGroupButton>
                    )}
                  </InputGroupAddon>
                </InputGroup>
              </form>
            </div>

            {empty && (
              <div className="mx-auto w-full max-w-2xl flex-[3_0_auto] px-4 pt-6 pb-4">
                <Examples onPick={submit} />
              </div>
            )}
          </div>

          <p className="shrink-0 p-4 text-center text-xs text-muted-foreground [&_a]:text-foreground [&_a]:underline-offset-4 [&_a:hover]:underline">
            Built with <a href="https://github.com/crewAIInc/crewAI">CrewAI</a>,{" "}
            <a href="https://github.com/ag-ui-protocol/ag-ui">AG-UI</a> and{" "}
            <a href="https://github.com/context-dot-dev/blood-browser">
              Blood Browser by Context.dev
            </a>
          </p>
        </section>

        {view && (
          <BrowserPane
            view={view}
            isLatest={view === latest}
            onLatest={() => setPicked(undefined)}
          />
        )}
      </SidebarInset>
    </SidebarProvider>
  );
}
