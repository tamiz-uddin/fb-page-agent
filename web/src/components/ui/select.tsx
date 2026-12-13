import { Check, ChevronDown } from "lucide-react";
import { Select as S } from "radix-ui";
import { cn } from "@/lib/utils";

/** Radix select. `""` is not a valid Radix value, so "all" stands in for it. */
export function Select<T extends string>({ value, onChange, options, label, className, disabled }: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string }[];
  label: string;
  className?: string;
  disabled?: boolean;
}) {
  return (
    <S.Root value={value} onValueChange={(v) => onChange(v as T)} disabled={disabled}>
      <S.Trigger
        aria-label={label}
        className={cn(
          // Radix SelectValue drops className, so truncate its span from here:
          // a long value (model ID) ellipsizes instead of wrapping to two lines.
          "inline-flex h-10 min-w-0 max-w-full items-center justify-between gap-2 rounded-lg border border-line bg-panel px-3 text-left text-base text-ink sm:h-9 sm:text-sm shadow-xs outline-none transition-colors hover:border-line-strong focus-visible:border-accent focus-visible:ring-3 focus-visible:ring-ring/40 data-[placeholder]:text-ink-3 disabled:pointer-events-none disabled:opacity-50 [&>span:first-child]:min-w-0 [&>span:first-child]:truncate",
          className,
        )}
      >
        <S.Value />
        <S.Icon className="shrink-0"><ChevronDown className="size-4 text-ink-3" /></S.Icon>
      </S.Trigger>
      <S.Portal>
        <S.Content
          position="popper"
          sideOffset={6}
          className="z-50 max-h-[min(20rem,var(--radix-select-content-available-height))] min-w-[var(--radix-select-trigger-width)] max-w-[calc(100vw-1rem)] overflow-hidden rounded-xl border border-line-strong bg-panel p-1 shadow-pop data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95"
        >
          <S.Viewport>
            {options.map((o) => (
              <S.Item
                key={o.value}
                value={o.value}
                className="relative flex min-h-10 cursor-default select-none items-center rounded-md py-2 pl-8 pr-3 text-sm sm:min-h-0 sm:py-1.5 text-ink-2 outline-none data-[highlighted]:bg-hover data-[highlighted]:text-ink data-[state=checked]:text-ink"
              >
                <S.ItemIndicator className="absolute left-2.5"><Check className="size-3.5 text-accent" /></S.ItemIndicator>
                <S.ItemText>{o.label}</S.ItemText>
              </S.Item>
            ))}
          </S.Viewport>
        </S.Content>
      </S.Portal>
    </S.Root>
  );
}
