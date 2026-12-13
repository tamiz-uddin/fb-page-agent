import { ToggleGroup } from "radix-ui";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** A single-choice pill control (tabs that filter, channel pickers). */
export function Segmented<T extends string>({ value, onChange, options, className, label, disabled }: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: ReactNode; count?: number }[];
  className?: string;
  label: string;
  disabled?: boolean;
}) {
  return (
    <ToggleGroup.Root
      type="single"
      disabled={disabled}
      value={value}
      onValueChange={(v) => v && onChange(v as T)}
      aria-label={label}
      className={cn("no-scrollbar inline-flex min-w-0 max-w-full gap-0.5 overflow-x-auto rounded-lg border border-line bg-panel-2 p-0.5 text-sm", className)}
    >
      {options.map((o) => (
        <ToggleGroup.Item
          key={o.value}
          value={o.value}
          className="inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1.5 text-ink-3 sm:min-h-8 sm:px-3 transition-colors hover:text-ink disabled:pointer-events-none disabled:opacity-50 data-[state=on]:bg-panel data-[state=on]:text-ink data-[state=on]:shadow-card"
        >
          {o.label}
          {o.count !== undefined && (
            <span className="tabular rounded-full bg-active px-1.5 text-[11px] text-ink-2">{o.count}</span>
          )}
        </ToggleGroup.Item>
      ))}
    </ToggleGroup.Root>
  );
}
