import { GlobeIcon } from "lucide-react";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import type { BrowserView } from "@/useThreads";

interface BrowserPaneProps {
  view: BrowserView;
  isLatest: boolean;
  onLatest: () => void;
}

/** What Blood Browser showed after one of the agent's steps. */
export function BrowserPane({ view, isLatest, onLatest }: BrowserPaneProps) {
  return (
    <section
      aria-label="Agent's browser"
      className="flex min-w-0 flex-col gap-3 p-4 max-lg:order-first max-lg:max-h-[38svh] max-lg:border-b lg:w-1/2 lg:border-l"
    >
      <InputGroup className="shrink-0">
        <InputGroupAddon>
          <GlobeIcon />
        </InputGroupAddon>
        <InputGroupInput readOnly aria-label="Page address" value={view.url} />
        {!isLatest && (
          <InputGroupAddon align="inline-end">
            <InputGroupButton onClick={onLatest}>Latest</InputGroupButton>
          </InputGroupAddon>
        )}
      </InputGroup>
      <div className="min-h-0 overflow-y-auto rounded-lg border">
        <img src={view.image} alt={`Screenshot of ${view.title || view.url}`} className="w-full" />
      </div>
      <p className="shrink-0 text-xs text-muted-foreground">
        Screenshot taken by Blood Browser after {isLatest ? "its latest" : "this"} step
      </p>
    </section>
  );
}
