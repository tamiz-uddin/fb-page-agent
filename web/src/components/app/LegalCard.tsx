import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Save, Scale } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Alert, QueryError, Skeleton } from "@/components/ui/misc";
import { api, type LegalDetails } from "@/lib/api";
import { keys } from "@/lib/queries";

const PAGES = [
  { path: "/privacy", label: "Privacy policy" },
  { path: "/terms", label: "Terms of service" },
  { path: "/data-deletion", label: "Data deletion" },
];

/** Details shown on the public privacy, terms and data deletion pages Meta requires. */
export function LegalCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: keys.legal, queryFn: api.legal });
  const [f, setF] = useState<LegalDetails | null>(null);
  useEffect(() => { if (q.data) setF((prev) => prev ?? q.data); }, [q.data]);
  const save = useMutation({
    mutationFn: () => api.saveLegal({ operator_name: f!.operator_name, contact_email: f!.contact_email, country: f!.country }),
    onSuccess: (n) => { qc.setQueryData(keys.legal, n); toast.success("Saved", { description: "The public pages show it now." }); },
    onError: (e: Error) => toast.error(e.message),
  });
  if (q.isError && !q.data) {
    return (
      <Card className="p-4">
        <QueryError title="Couldn't load public page details" error={q.error}
          retrying={q.isFetching} onRetry={() => q.refetch()} />
      </Card>
    );
  }
  if (!f || !q.data) return <Card className="p-4"><Skeleton className="h-24" /></Card>;
  const dirty = ["operator_name", "contact_email", "country"].some((k) => f[k as keyof LegalDetails] !== q.data[k as keyof LegalDetails]);
  const base = window.location.origin;

  return (
    <Card className="@container">
      <CardHeader title="Public pages for Meta" icon={<Scale />}
        subtitle="Meta needs a privacy policy and data deletion page before the app can go live. These are served by this tool." />
      <div className="space-y-4 p-4">
        {!q.data.ready && <Alert tone="warning">Add your name and a contact email: the pages show them to the public.</Alert>}
        <div className="grid gap-4 @min-[32rem]:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)]">
          <div className="min-w-0 space-y-1.5"><Label htmlFor="lg-name">Your name or business</Label>
            <Input id="lg-name" value={f.operator_name} onChange={(e) => setF({ ...f, operator_name: e.target.value })} /></div>
          <div className="min-w-0 space-y-1.5"><Label htmlFor="lg-email">Contact email</Label>
            <Input id="lg-email" type="email" value={f.contact_email} onChange={(e) => setF({ ...f, contact_email: e.target.value })} /></div>
          <div className="min-w-0 space-y-1.5"><Label htmlFor="lg-country">Country</Label>
            <Input id="lg-country" value={f.country} onChange={(e) => setF({ ...f, country: e.target.value })} /></div>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
          {PAGES.map((p) => (
            <a key={p.path} href={p.path} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent hover:underline">
              {p.label}<ExternalLink className="size-3" />
            </a>
          ))}
          <span className="min-w-0 break-all text-ink-3">Deletion callback for Meta: <code className="font-mono">{base}/data-deletion/callback</code></span>
        </div>
        <p className="text-[11px] text-ink-3">The text describes what this tool does. It is a starting point, not legal advice: have it checked for your country.</p>
        <div className="flex justify-end">
          <Button variant="primary" icon={<Save />} disabled={!dirty || save.isPending} loading={save.isPending} onClick={() => save.mutate()}>Save</Button>
        </div>
      </div>
    </Card>
  );
}
