import { Toaster as Sonner } from "sonner";
import { useTheme } from "@/lib/theme";

export function Toaster() {
  const { resolved } = useTheme();
  return (
    <Sonner
      theme={resolved}
      position="bottom-right"
      toastOptions={{
        classNames: {
          toast: "!rounded-xl !border !border-line-strong !bg-panel !text-ink !shadow-pop !font-sans",
          description: "!text-ink-3",
        },
      }}
    />
  );
}
