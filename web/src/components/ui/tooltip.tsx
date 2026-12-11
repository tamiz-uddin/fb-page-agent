import { Tooltip as T } from "radix-ui";
import type { ReactNode } from "react";

export const TooltipProvider = T.Provider;

export function Tooltip({ content, children, side = "top" }: { content: ReactNode; children: ReactNode; side?: "top" | "right" | "bottom" | "left" }) {
  return (
    <T.Root>
      <T.Trigger asChild>{children}</T.Trigger>
      <T.Portal>
        <T.Content
          side={side}
          sideOffset={6}
          className="z-50 rounded-md border border-line-strong bg-panel-3 px-2 py-1 text-xs text-ink shadow-pop animate-in fade-in-0 zoom-in-95"
        >
          {content}
        </T.Content>
      </T.Portal>
    </T.Root>
  );
}
