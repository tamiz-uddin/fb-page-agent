import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Send, Unplug } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Alert, Kbd, QueryError, Skeleton } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import { cn } from "@/lib/utils";

export function TelegramCard() {
  const qc = useQueryClient();
  const [pairing, setPairing] = useState<{ link: string; expires_at: number } | null>(null);
  const status = useQuery({
    queryKey: keys.telegram,
    queryFn: api.telegram,
    // The live stream reports the connection; polling is only a fallback while waiting for it.
    refetchInterval: pairing ? 4000 : false,
  });
  const s = status.data;
  const connected = s?.connected ?? false;
  if (pairing && connected) setPairing(null);

  const pair = useMutation({
    mutationFn: api.telegramPair,
    onSuccess: (p) => {
      setPairing(p);
      window.open(p.link, "_blank", "noopener,noreferrer");
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const test = useMutation({
    mutationFn: api.telegramTest,
    onSuccess: () => toast.success("Test message sent to Telegram"),
    onError: (e: Error) => toast.error(e.message),
  });
  const disconnect = useMutation({
    mutationFn: api.telegramDisconnect,
    onSuccess: (next) => { qc.setQueryData(keys.telegram, next); toast.success("Telegram disconnected"); },
    onError: (e: Error) => toast.error(e.message),
  });

  return (
    <Card>
      <CardHeader title="Telegram approvals"
        subtitle="Drafts, escalations and failures come to your phone with Send, Edit and Skip buttons."
        icon={<Send />} />
      <div className="flex flex-wrap items-center gap-4 p-4">
        <span className={cn("grid size-10 place-items-center rounded-xl",
          connected ? "bg-good/12 text-good" : "bg-panel-2 text-ink-3")}>
          <Send className="size-5" />
        </span>
        <div className="min-w-0 flex-1 basis-48">
          <p className="break-all text-sm font-medium">
            {s?.bot_username ? `@${s.bot_username}` : "Telegram bot"}
          </p>
          {!s ? <Skeleton className="mt-1 h-4 w-48 max-w-full" /> : (
            <p className="mt-0.5 text-xs text-ink-3">
              {!s.configured ? "Not set up. Add a bot token to the server first."
                : s.error ? "The bot token was rejected or Telegram is unreachable."
                : connected ? "Connected to your chat. Only that chat can approve."
                : pairing ? "Waiting for you to press Start in Telegram…"
                : "Not connected."}
            </p>
          )}
        </div>
        {s?.configured && !s.error && (connected ? (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={() => test.mutate()} loading={test.isPending} disabled={disconnect.isPending}>Send test</Button>
            <Button size="sm" variant="danger" icon={<Unplug />} onClick={() => disconnect.mutate()}
              loading={disconnect.isPending} disabled={test.isPending}>Disconnect</Button>
          </div>
        ) : (
          <Button variant="primary" size="sm" icon={<ExternalLink />} onClick={() => pair.mutate()} loading={pair.isPending}>
            {pairing ? "New link" : "Connect"}
          </Button>
        ))}
      </div>

      {status.isError && !s && (
        <div className="px-4 pb-4">
          <QueryError title="Couldn't load Telegram status" error={status.error}
            retrying={status.isFetching} onRetry={() => status.refetch()} />
        </div>
      )}
      {pairing && !connected && (
        <div className="px-4 pb-4">
          <Alert tone="info">
            Telegram should have opened. Press <strong>Start</strong> in the chat with the bot.
            If it did not open, <a className="font-medium underline" href={pairing.link} target="_blank"
              rel="noopener noreferrer">open the link</a> on the device where you use Telegram.
            The link works once and expires in 10 minutes.
          </Alert>
        </div>
      )}
      {s && !s.configured && (
        <div className="px-4 pb-4">
          <Alert tone="info">
            <ol className="list-decimal space-y-1 pl-4">
              <li>In Telegram, message <strong>@BotFather</strong>, send <Kbd>/newbot</Kbd> and follow the steps.</li>
              <li>Put the token it gives you in <code>fb_agent/.env</code> as <code>TELEGRAM_BOT_TOKEN=</code>.</li>
              <li>Restart the server, then come back here and press Connect.</li>
            </ol>
          </Alert>
        </div>
      )}
      {s?.error && (
        <div className="px-4 pb-4">
          <Alert tone="warning">Telegram said: {s.error}. Check TELEGRAM_BOT_TOKEN in the server's .env.</Alert>
        </div>
      )}
    </Card>
  );
}
