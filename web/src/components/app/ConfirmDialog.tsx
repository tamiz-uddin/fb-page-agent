import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

/** An in-page confirmation (browser confirm() dialogs block the page and look out of place). */
export function ConfirmDialog({ open, onOpenChange, title, description, action, onConfirm, loading, danger = true }: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: ReactNode;
  action: string;
  onConfirm: () => void;
  loading?: boolean;
  danger?: boolean;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <div className="space-y-2 px-4 pt-4">
          <DialogTitle className="text-base font-semibold">{title}</DialogTitle>
          <DialogDescription className="text-sm text-ink-2">{description}</DialogDescription>
        </div>
        <div className="flex flex-col-reverse gap-2 px-4 py-3 sm:flex-row sm:justify-end">
          <Button className="w-full sm:w-auto" disabled={loading} onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button className="w-full sm:w-auto" variant={danger ? "danger" : "primary"} disabled={loading}
            onClick={() => { if (!loading) onConfirm(); }} loading={loading}>{action}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
