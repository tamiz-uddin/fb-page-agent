import { cva, type VariantProps } from "class-variance-authority";
import { Loader2 } from "lucide-react";
import { Slot } from "radix-ui";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils";

export const buttonVariants = cva(
  "inline-flex shrink-0 select-none items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-medium transition-[background-color,border-color,color,box-shadow,transform] duration-150 active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary:
          "bg-accent text-accent-ink shadow-xs hover:bg-accent/90 [box-shadow:inset_0_1px_0_rgb(255_255_255/0.15),var(--shadow-xs)]",
        secondary: "border border-line-strong bg-panel text-ink shadow-xs hover:bg-panel-2",
        ghost: "text-ink-2 hover:bg-hover hover:text-ink",
        danger: "border border-critical/35 bg-critical/10 text-critical hover:bg-critical/15",
        link: "h-auto px-0 text-accent underline-offset-4 hover:underline",
      },
      size: {
        // Touch-first heights on small screens, compact from sm up.
        sm: "h-9 px-3 text-xs sm:h-8",
        md: "h-10 px-3.5 text-sm sm:h-9",
        lg: "h-11 px-4 text-sm sm:h-10",
        icon: "size-10 sm:size-9",
      },
    },
    defaultVariants: { variant: "secondary", size: "md" },
  },
);

type ButtonProps = ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & { asChild?: boolean; loading?: boolean; icon?: ReactNode };

export function Button({ className, variant, size, asChild, loading, icon, children, disabled, ...props }: ButtonProps) {
  const Comp = asChild ? Slot.Root : "button";
  return (
    <Comp className={cn(buttonVariants({ variant, size }), className)} disabled={disabled || loading} {...props}>
      {asChild ? children : (
        <>
          {loading ? <Loader2 className="animate-spin" aria-hidden /> : icon}
          {children}
        </>
      )}
    </Comp>
  );
}
