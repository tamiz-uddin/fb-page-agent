import { RefreshCw, TriangleAlert } from "lucide-react";
import { useState } from "react";
import type { ComponentProps, ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { initials } from "@/lib/format";
import { cn } from "@/lib/utils";

export function Skeleton({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("animate-pulse rounded-md bg-active", className)} {...props} />;
}

export function Kbd({ className, ...props }: ComponentProps<"kbd">) {
  return (
    <kbd
      className={cn(
        "inline-flex h-5 min-w-5 items-center justify-center rounded-[5px] border border-line-strong bg-panel-2 px-1 font-sans text-[10px] font-medium text-ink-3",
        className,
      )}
      {...props}
    />
  );
}

export function Empty({ icon, title, hint, action, className }: {
  icon: ReactNode; title: string; hint?: ReactNode; action?: ReactNode; className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center justify-center gap-3 px-6 py-14 text-center", className)}>
      <div className="relative grid size-12 place-items-center rounded-2xl border border-line bg-panel-2 text-ink-3 shadow-xs [&_svg]:size-5">
        {icon}
      </div>
      <div>
        <p className="text-sm font-medium text-ink">{title}</p>
        {hint && <p className="mx-auto mt-1 max-w-sm text-xs leading-relaxed text-ink-3">{hint}</p>}
      </div>
      {action}
    </div>
  );
}

export function Alert({ tone = "critical", icon, children, className }: {
  tone?: "critical" | "warning" | "info"; icon?: ReactNode; children: ReactNode; className?: string;
}) {
  const tones = {
    critical: "border-critical/30 bg-critical/8 text-critical",
    warning: "border-warning/30 bg-warning/8 text-warning",
    info: "border-info/30 bg-info/8 text-info",
  };
  return (
    <div role={tone === "critical" ? "alert" : "status"}
      className={cn("flex items-start gap-2.5 rounded-lg border px-3.5 py-2.5 text-xs leading-relaxed [&_svg]:mt-px [&_svg]:size-4 [&_svg]:shrink-0", tones[tone], className)}>
      {icon}
      <div className="min-w-0 flex-1 text-ink-2 [&_strong]:font-medium [&_strong]:text-ink">{children}</div>
    </div>
  );
}

/** A failed query, shown instead of an empty state or an endless skeleton. */
export function QueryError({ error, onRetry, retrying, title = "Couldn't load this", className }: {
  error: unknown; onRetry?: () => unknown; retrying?: boolean; title?: string; className?: string;
}) {
  const message = error instanceof Error ? error.message : "Something went wrong";
  return (
    <div role="alert" className={cn(
      "flex flex-wrap items-center gap-3 rounded-lg border border-critical/30 bg-critical/8 px-3.5 py-2.5 text-xs leading-relaxed",
      className)}>
      <TriangleAlert className="size-4 shrink-0 text-critical" aria-hidden />
      <p className="min-w-0 flex-1 text-ink-2">
        <strong className="font-medium text-ink">{title}.</strong> {message}
      </p>
      {onRetry && (
        <Button size="sm" variant="secondary" icon={<RefreshCw />} loading={retrying}
          onClick={() => void onRetry()}>Retry</Button>
      )}
    </div>
  );
}

export function Avatar({ name, src, className }: { name: string; src?: string | null; className?: string }) {
  // Stable hue from the name so each person keeps their colour; the photo covers it once loaded.
  const [failed, setFailed] = useState(false);
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return (
    <span
      aria-hidden
      className={cn("relative grid size-8 shrink-0 place-items-center overflow-hidden rounded-full text-[11px] font-semibold text-white", className)}
      style={{ background: `linear-gradient(135deg, hsl(${h} 55% 50%), hsl(${(h + 40) % 360} 60% 40%))` }}
    >
      {initials(name)}
      {src && !failed && (
        <img src={src} alt="" loading="lazy" onError={() => setFailed(true)}
          className="absolute inset-0 size-full object-cover" />
      )}
    </span>
  );
}
