import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Download, KeyRound, ShieldCheck, ShieldOff } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { CloseButton, Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input, Label } from "@/components/ui/input";
import { Alert, QueryError, Skeleton } from "@/components/ui/misc";
import { api, type TwoFactorSetup } from "@/lib/api";
import { keys } from "@/lib/queries";
import { cn } from "@/lib/utils";

type DialogKind = "setup" | "disable" | "codes" | null;

export function SecurityCard() {
  const status = useQuery({ queryKey: keys.security, queryFn: api.security });
  const [open, setOpen] = useState<DialogKind>(null);
  const on = status.data?.two_factor;

  return (
    <Card>
      <CardHeader title="Security" subtitle="Protect the dashboard: it is reachable from the internet." icon={<ShieldCheck />} />
      <div className="flex flex-wrap items-center gap-4 p-4">
        <span className={cn("grid size-10 place-items-center rounded-xl", on ? "bg-good/12 text-good" : "bg-warning/12 text-warning")}>
          {on ? <ShieldCheck className="size-5" /> : <ShieldOff className="size-5" />}
        </span>
        <div className="min-w-0 flex-1 basis-48">
          <p className="text-sm font-medium">Two-step sign-in</p>
          {!status.data ? <Skeleton className="mt-1 h-4 w-48 max-w-full" /> : (
            <p className="mt-0.5 text-xs text-ink-3">
              {on
                ? `On. ${status.data.recovery_codes_left} recovery code${status.data.recovery_codes_left === 1 ? "" : "s"} left.`
                : "Off. Anyone with the password can sign in."}
            </p>
          )}
        </div>
        {status.data && (on ? (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" icon={<KeyRound />} onClick={() => setOpen("codes")}>New recovery codes</Button>
            <Button size="sm" variant="danger" onClick={() => setOpen("disable")}>Turn off</Button>
          </div>
        ) : (
          <Button variant="primary" size="sm" icon={<ShieldCheck />} onClick={() => setOpen("setup")}>Turn on</Button>
        ))}
      </div>
      {status.isError && !status.data && (
        <div className="px-4 pb-4">
          <QueryError title="Couldn't load security status" error={status.error}
            retrying={status.isFetching} onRetry={() => status.refetch()} />
        </div>
      )}
      {on && status.data && status.data.recovery_codes_left <= 2 && (
        <div className="px-4 pb-4">
          <Alert tone="warning">
            <strong>Few recovery codes left.</strong> Make new ones so you are not locked out if you lose your phone.
          </Alert>
        </div>
      )}

      <Dialog open={open !== null} onOpenChange={(o) => !o && setOpen(null)}>
        <DialogContent aria-describedby={undefined}>
          {open === "setup" && <SetupFlow onDone={() => setOpen(null)} />}
          {open === "disable" && (
            <CodePrompt title="Turn off two-step sign-in" action="Turn off" danger
              description="Enter a current code from your authenticator app, or a recovery code."
              run={(code) => api.twoFactorDisable(code)}
              onDone={() => { toast.success("Two-step sign-in is off"); setOpen(null); }} />
          )}
          {open === "codes" && <NewCodes onDone={() => setOpen(null)} />}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

function DialogHeader({ title, description }: { title: string; description?: string }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line px-4 py-3">
      <div className="min-w-0">
        <DialogTitle className="break-words text-base font-semibold">{title}</DialogTitle>
        {description && <DialogDescription className="mt-1 text-xs text-ink-3">{description}</DialogDescription>}
      </div>
      <CloseButton />
    </div>
  );
}

function SetupFlow({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient();
  const setup = useQuery({ queryKey: ["2fa-setup"], queryFn: api.twoFactorSetup, staleTime: Infinity, gcTime: 0, retry: false });
  const [codes, setCodes] = useState<string[] | null>(null);
  const [code, setCode] = useState("");
  const enable = useMutation({
    mutationFn: () => api.twoFactorEnable(code.trim()),
    onSuccess: (r) => {
      setCodes(r.recovery_codes);
      qc.invalidateQueries({ queryKey: keys.security });
    },
  });

  if (codes) return <RecoveryCodes codes={codes} onDone={() => { toast.success("Two-step sign-in is on"); onDone(); }} />;

  return (
    <>
      <DialogHeader title="Turn on two-step sign-in" description="After your password, you will also enter a code from an app on your phone." />
      <form className="space-y-4 p-4" onSubmit={(e: FormEvent) => { e.preventDefault(); if (!enable.isPending) enable.mutate(); }}>
        <ol className="space-y-4 text-sm">
          <li className="flex gap-4">
            <StepNo n={1} />
            <div className="min-w-0 flex-1">
              <p className="font-medium">Scan this with an authenticator app</p>
              <p className="mt-0.5 text-xs text-ink-3">For example Google Authenticator, Microsoft Authenticator, 2FAS or a password manager.</p>
              {setup.isError ? (
                <QueryError className="mt-3" title="Couldn't start two-step setup" error={setup.error}
                  retrying={setup.isFetching} onRetry={() => setup.refetch()} />
              ) : !setup.data ? (
                <Skeleton className="mt-3 size-44 max-w-full" />
              ) : (
                <QrAndSecret setup={setup.data} />
              )}
            </div>
          </li>
          <li className="flex gap-4">
            <StepNo n={2} />
            <div className="min-w-0 flex-1 space-y-1.5">
              <Label htmlFor="setup-code" className="text-sm font-medium text-ink">Enter the 6-digit code it shows</Label>
              <Input id="setup-code" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code"
                inputMode="numeric" maxLength={6} placeholder="123456" className="h-11 max-w-44 font-mono text-lg tracking-[0.3em]" />
              {enable.isError && <Alert className="mt-2">{enable.error.message}</Alert>}
            </div>
          </li>
        </ol>
        <div className="flex justify-end gap-2 border-t border-line pt-4">
          <Button type="submit" variant="primary" loading={enable.isPending} disabled={code.trim().length !== 6 || !setup.data}>
            Turn on
          </Button>
        </div>
      </form>
    </>
  );
}

function QrAndSecret({ setup }: { setup: TwoFactorSetup }) {
  const [shown, setShown] = useState(false);
  return (
    <div className="mt-3 flex flex-wrap items-start gap-4">
      <img src={setup.qr_svg} alt="QR code for your authenticator app" className="size-44 max-w-full rounded-xl border border-line bg-white p-1" />
      <div className="min-w-0 flex-1 space-y-2 text-xs text-ink-3">
        <p>Can't scan? Type this key into the app instead.</p>
        {shown ? (
          <code className="block break-all rounded-lg border border-line bg-panel-2 px-3 py-2 font-mono text-[13px] tracking-wider text-ink">
            {setup.secret.match(/.{1,4}/g)?.join(" ")}
          </code>
        ) : (
          <Button size="sm" variant="secondary" type="button" onClick={() => setShown(true)}>Show key</Button>
        )}
      </div>
    </div>
  );
}

function StepNo({ n }: { n: number }) {
  return <span className="grid size-6 shrink-0 place-items-center rounded-full bg-accent text-xs font-semibold text-accent-ink">{n}</span>;
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const [saved, setSaved] = useState(false);
  const [copied, setCopied] = useState(false);
  const text = `Page Agent recovery codes (each works once)\n\n${codes.join("\n")}\n`;

  function download() {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "page-agent-recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <>
      <DialogHeader title="Save your recovery codes" description="If you lose your phone, each of these lets you sign in once. They are shown only now." />
      <div className="space-y-4 p-4">
        <ul className="grid grid-cols-2 gap-2 rounded-xl border border-line bg-panel-2 p-4 font-mono text-sm">
          {codes.map((c) => <li key={c} className="tabular min-w-0 break-all text-center tracking-wider">{c}</li>)}
        </ul>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" icon={copied ? <Check /> : <Copy />}
            onClick={async () => { await navigator.clipboard.writeText(text); setCopied(true); }}>
            {copied ? "Copied" : "Copy"}
          </Button>
          <Button size="sm" icon={<Download />} onClick={download}>Download .txt</Button>
        </div>
        <label className="flex items-center gap-2 text-sm text-ink-2">
          <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} className="size-4 accent-[var(--accent)]" />
          I have saved these somewhere safe (for example a password manager)
        </label>
      </div>
      <div className="flex justify-end border-t border-line px-4 py-3">
        <Button variant="primary" disabled={!saved} onClick={onDone}>Done</Button>
      </div>
    </>
  );
}

function NewCodes({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient();
  const [codes, setCodes] = useState<string[] | null>(null);
  if (codes) return <RecoveryCodes codes={codes} onDone={onDone} />;
  return (
    <CodePrompt title="New recovery codes" action="Make new codes"
      description="Your old recovery codes stop working. Enter a current code from your authenticator app."
      run={(code) => api.newRecoveryCodes(code)}
      onDone={(r) => { setCodes((r as { recovery_codes: string[] }).recovery_codes); qc.invalidateQueries({ queryKey: keys.security }); }} />
  );
}

function CodePrompt<T>({ title, description, action, danger, run, onDone }: {
  title: string; description: string; action: string; danger?: boolean;
  run: (code: string) => Promise<T>; onDone: (r: T) => void;
}) {
  const qc = useQueryClient();
  const [code, setCode] = useState("");
  const m = useMutation({
    mutationFn: () => run(code.trim()),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: keys.security });
      onDone(r);
    },
  });
  return (
    <>
      <DialogHeader title={title} description={description} />
      <form className="space-y-4 p-4" onSubmit={(e) => { e.preventDefault(); if (!m.isPending) m.mutate(); }}>
        <div className="space-y-1.5">
          <Label htmlFor="confirm-code">Code</Label>
          <Input id="confirm-code" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code"
            maxLength={20} autoFocus placeholder="123456" className="h-11 font-mono text-lg tracking-[0.2em]" />
        </div>
        {m.isError && <Alert>{m.error.message}</Alert>}
        <div className="flex justify-end gap-2 border-t border-line pt-4">
          <Button type="submit" variant={danger ? "danger" : "primary"} loading={m.isPending} disabled={code.trim().length < 6}>{action}</Button>
        </div>
      </form>
    </>
  );
}
