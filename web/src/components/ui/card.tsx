import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils";

export function Card({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("rounded-xl border border-line bg-panel shadow-card", className)} {...props} />;
}

export function CardHeader({ title, subtitle, icon, right, className }: {
  title: ReactNode; subtitle?: ReactNode; icon?: ReactNode; right?: ReactNode; className?: string;
}) {
  return (
    <div className={cn("flex flex-wrap items-start justify-between gap-x-3 gap-y-2 border-b border-line px-4 py-3", className)}>
      <div className="flex min-w-0 items-start gap-2.5">
        {icon && <span className="mt-0.5 text-ink-3 [&_svg]:size-4">{icon}</span>}
        <div className="min-w-0">
          <h2 className="break-words text-sm font-semibold tracking-tight text-ink">{title}</h2>
          {subtitle && <p className="mt-0.5 break-words text-xs text-ink-3">{subtitle}</p>}
        </div>
      </div>
      {right ? <div className="min-w-0 max-w-full">{right}</div> : null}
    </div>
  );
}
