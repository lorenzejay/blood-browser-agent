import type { ToolCall } from "@ag-ui/client";
import {
  CodeIcon,
  GlobeIcon,
  ListIcon,
  type LucideIcon,
  MousePointerClickIcon,
  RotateCwIcon,
  SearchIcon,
  TextCursorInputIcon,
  TextIcon,
} from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from "@/components/ui/trace";

function describe(call: ToolCall): [LucideIcon, string] {
  let args: Record<string, string> = {};
  try {
    args = JSON.parse(call.function.arguments);
  } catch {
    // Arguments are still arriving.
  }
  const { action, url, query, ref, value, key } = args;
  switch (action) {
    case "open":
      return [GlobeIcon, `Open ${url?.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}`];
    case "search":
      return [SearchIcon, `Search “${query}”`];
    case "read":
      return [TextIcon, "Read the page"];
    case "html":
      return [CodeIcon, "Get the HTML"];
    case "elements":
      return [ListIcon, "List links and fields"];
    case "click":
      return [MousePointerClickIcon, `Click ${ref}`];
    case "fill":
      return [TextCursorInputIcon, `Type “${value}” into ${ref}`];
    case "select":
      return [TextCursorInputIcon, `Choose “${value}” in ${ref}`];
    case "press":
      return [TextCursorInputIcon, `Press ${key}`];
    default:
      return [GlobeIcon, call.function.name];
  }
}

const isFailure = (result: string) =>
  result.startsWith("Error:") || result.startsWith("Tool error");

interface StepsProps {
  calls: ToolCall[];
  /** Tool results by tool call ID. */
  results: Map<string, string>;
  /** The agent is still on these steps. */
  active: boolean;
  /** Tool calls that have a screenshot. */
  seen: Set<string>;
  shown?: string;
  onShow: (toolCallId: string) => void;
  /** Runs a failed step again. Absent when that isn't possible now. */
  onRetry?: (toolCallId: string) => void;
}

/** The browser actions the agent took in a row. A step shows its screenshot when clicked. */
export function Steps({ calls, results, active, seen, shown, onShow, onRetry }: StepsProps) {
  const [open, setOpen] = useState<boolean>();
  const failures = calls.filter((call) => isFailure(results.get(call.id) ?? "")).length;

  return (
    <TraceCollapsible open={open ?? active} onOpenChange={setOpen}>
      <TraceCollapsibleTrigger>
        <TraceLine status={active ? "running" : undefined}>
          <TraceIcon>
            <GlobeIcon />
          </TraceIcon>
          <TraceTitle>{active ? "Browsing" : "Browsed"}</TraceTitle>
          <TraceDescription>
            {calls.length} {calls.length === 1 ? "step" : "steps"}
            {failures > 0 && `, ${failures} failed`}
          </TraceDescription>
        </TraceLine>
      </TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <Trace>
          {calls.map((call) => {
            const [Icon, title] = describe(call);
            const result = results.get(call.id);
            const failed = result !== undefined && isFailure(result);
            const stopped = result === undefined && !active;
            const line = (
              <TraceLine
                status={failed ? "error" : result === undefined && active ? "running" : undefined}
                className={call.id === shown ? "text-foreground" : undefined}
              >
                <TraceIcon>
                  <Icon />
                </TraceIcon>
                <TraceTitle>{title}</TraceTitle>
                {(failed || stopped) && (
                  <TraceDescription>{failed ? "Failed" : "Stopped"}</TraceDescription>
                )}
              </TraceLine>
            );
            return (
              <div key={call.id} className="flex min-w-0 items-center gap-1">
                {seen.has(call.id) ? (
                  <button
                    type="button"
                    className="min-w-0 rounded-lg text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/30"
                    aria-pressed={call.id === shown}
                    onClick={() => onShow(call.id)}
                  >
                    {line}
                  </button>
                ) : (
                  line
                )}
                {failed && onRetry && (
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    className="-my-1"
                    aria-label={`Retry: ${title}`}
                    title="Retry this step"
                    onClick={() => onRetry(call.id)}
                  >
                    <RotateCwIcon />
                  </Button>
                )}
              </div>
            );
          })}
        </Trace>
      </TraceCollapsibleContent>
    </TraceCollapsible>
  );
}
