import { SquarePenIcon, Trash2Icon } from "lucide-react";
import { useEffect, useState } from "react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupContent,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar";
import type { ThreadSummary } from "@/useThreads";

interface ThreadListProps {
  threads: ThreadSummary[];
  threadId: string;
  onStart: () => void;
  onRemove: (id: string) => void;
}

export function ThreadList({ threads, threadId, onStart, onRemove }: ThreadListProps) {
  const { setOpenMobile } = useSidebar();
  const [asking, setAsking] = useState(false);
  const [target, setTarget] = useState<ThreadSummary>();

  useEffect(() => setOpenMobile(false), [threadId]);

  return (
    <Sidebar>
      <SidebarHeader>
        <div className="flex h-8 items-center gap-2 px-2 text-sm font-medium">
          <img src="/drop.svg" alt="" className="size-4" />
          Blood Browser agent
        </div>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton onClick={onStart}>
              <SquarePenIcon />
              New chat
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupContent>
            <SidebarMenu aria-label="Chats">
              {threads.map((thread) => (
                <SidebarMenuItem key={thread.id}>
                  <SidebarMenuButton
                    isActive={thread.id === threadId}
                    render={
                      <a
                        href={`#${thread.id}`}
                        aria-current={thread.id === threadId ? "page" : undefined}
                      />
                    }
                  >
                    <span>{thread.title}</span>
                  </SidebarMenuButton>
                  <SidebarMenuAction
                    showOnHover
                    aria-label={`Delete ${thread.title}`}
                    onClick={() => {
                      setTarget(thread);
                      setAsking(true);
                    }}
                  >
                    <Trash2Icon />
                  </SidebarMenuAction>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>

      <AlertDialog open={asking} onOpenChange={setAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this chat?</AlertDialogTitle>
            <AlertDialogDescription>
              “{target?.title}” and its screenshots will be deleted for good.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                setAsking(false);
                if (target) onRemove(target.id);
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Sidebar>
  );
}
