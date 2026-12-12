import { X } from "lucide-react";
import { Dialog as D } from "radix-ui";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils";

export const Dialog = D.Root;
export const DialogTrigger = D.Trigger;
export const DialogClose = D.Close;
export const DialogTitle = D.Title;
export const DialogDescription = D.Description;

function Overlay() {
  return (
    <D.Overlay className="fixed inset-0 z-40 bg-overlay backdrop-blur-[2px] data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0" />
  );
}

export function DialogContent({ className, children, ...props }: ComponentProps<typeof D.Content>) {
  return (
    <D.Portal>
      <Overlay />
      <D.Content
        className={cn(
          // Bottom sheet on phones (thumb reach, full width, safe area),
          // centred dialog from sm up. Always scrolls within the viewport.
          "fixed inset-x-0 bottom-0 z-50 max-h-[calc(100dvh-1.5rem)] w-full overflow-y-auto rounded-t-2xl border border-line-strong bg-panel pb-[env(safe-area-inset-bottom)] shadow-pop outline-none",
          "sm:inset-x-auto sm:bottom-auto sm:left-1/2 sm:top-[10vh] sm:w-[calc(100%-2rem)] sm:max-w-lg sm:-translate-x-1/2 sm:rounded-2xl sm:pb-0",
          "data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-[0.97] data-[state=open]:slide-in-from-top-2",
          "data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-[0.97]",
          className,
        )}
        {...props}
      >
        {children}
      </D.Content>
    </D.Portal>
  );
}

export function SheetContent({ className, children, title, ...props }: ComponentProps<typeof D.Content> & { title?: ReactNode }) {
  return (
    <D.Portal>
      <Overlay />
      <D.Content
        className={cn(
          "fixed inset-y-0 right-0 z-50 flex h-dvh w-full flex-col border-l border-line bg-panel pb-[env(safe-area-inset-bottom)] shadow-pop outline-none sm:max-w-xl",
          "data-[state=open]:animate-in data-[state=open]:slide-in-from-right-8 data-[state=open]:fade-in-0 data-[state=open]:duration-200",
          "data-[state=closed]:animate-out data-[state=closed]:slide-out-to-right-8 data-[state=closed]:fade-out-0 data-[state=closed]:duration-150",
          className,
        )}
        {...props}
      >
        {title && <D.Title className="sr-only">{title}</D.Title>}
        {children}
      </D.Content>
    </D.Portal>
  );
}

export function CloseButton({ className }: { className?: string }) {
  return (
    <D.Close
      className={cn("grid size-10 shrink-0 place-items-center rounded-lg text-ink-3 sm:size-8 transition-colors hover:bg-hover hover:text-ink", className)}
      aria-label="Close"
    >
      <X className="size-4" />
    </D.Close>
  );
}
