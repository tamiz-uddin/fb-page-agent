import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, ListChecks, Play, RotateCcw, SkipForward, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { PageHeader } from "@/components/app/EventList";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { Empty, QueryError, Skeleton } from "@/components/ui/misc";
import { api, type Plan, type PlanStep } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import { keys } from "@/lib/queries";
import { useOpenEvent } from "@/router";

const KIND_LABEL: Record<PlanStep["kind"], string> = {
  reply: "Reply", hide: "Hide comment", resolve: "Mark resolved", post: "Draft post",
};
const STEP_TONE: Record<PlanStep["status"], string> = {
  pending: "bg-panel-2 text-ink-3", running: "bg-warning/15 text-warning",
  done: "bg-accent/12 text-accent", skipped: "bg-panel-2 text-ink-3", failed: "bg-critical/12 text-critical",
};
const PLAN_TONE: Record<Plan["status"], string> = {
  active: "bg-warning/15 text-warning", done: "bg-accent/12 text-accent", cancelled: "bg-panel-2 text-ink-3",
};

function invalidateAll(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: keys.plans });
  qc.invalidateQueries({ queryKey: ["events"] });
  qc.invalidateQueries({ queryKey: ["posts"] });
  qc.invalidateQueries({ queryKey: ["threads"] });
}

export function PlansPage() {
  const qc = useQueryClient();
  const plans = useQuery({ queryKey: keys.plans, queryFn: api.plans });
  const [goal, setGoal] = useState("");

  const create = useMutation({
    mutationFn: (g: string) => api.createPlan(g),
    onSuccess: () => {
      setGoal("");
      invalidateAll(qc);
      toast.success("Plan drafted", { description: "Review each step, edit if needed, then run it yourself." });
    },
    onError: (e: Error) => toast.error(e.message),
  });

  return (
    <div className="pb-12">
      <PageHeader title="Plans"
        subtitle="Tell the agent a goal — it drafts the steps, you run, edit or skip each one. Nothing happens without you." />
      <div className="space-y-6 px-4 lg:px-8">
        <Card>
          <CardHeader title="New plan" icon={<ListChecks />}
            subtitle="Example: “answer everyone waiting in my inbox politely in Banglish” or “hide the spam comments and draft a post about tonight's match”. The agent can only use the open items in the Inbox." />
          <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); if (goal.trim() && !create.isPending) create.mutate(goal); }}>
            <Textarea value={goal} onChange={(e) => setGoal(e.target.value)} rows={3} maxLength={2000}
              aria-label="Goal for the agent" placeholder="e.g. Reply to all my friends' messages from today, keep it casual" />
            <div>
              <Button type="submit" variant="primary" icon={<ListChecks />} disabled={!goal.trim() || goal.trim().length < 3}
                loading={create.isPending}>Draft plan</Button>
            </div>
          </form>
        </Card>

        {plans.isError && (
          <QueryError title="Couldn't load plans" error={plans.error}
            retrying={plans.isFetching} onRetry={() => plans.refetch()} />
        )}
        {plans.isLoading ? (
          <Card className="p-5"><Skeleton className="h-24 w-full" /></Card>
        ) : !plans.data?.length ? (plans.isError ? null : (
          <Empty icon={<ListChecks />} title="No plans yet" hint="Describe a goal above; the agent drafts the steps and you stay in control." />
        )) : (
          plans.data.map((plan) => <PlanCard key={plan.id} plan={plan} />)
        )}
      </div>
    </div>
  );
}

function PlanCard({ plan }: { plan: Plan }) {
  const qc = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => api.cancelPlan(plan.id),
    onSuccess: () => { invalidateAll(qc); toast.success("Plan cancelled"); },
    onError: (e: Error) => toast.error(e.message),
  });
  const remove = useMutation({
    mutationFn: () => api.deletePlan(plan.id),
    onSuccess: () => { invalidateAll(qc); toast.success("Plan deleted"); },
    onError: (e: Error) => toast.error(e.message),
  });
  const pending = plan.steps.filter((s) => s.status === "pending").length;
  const failed = plan.steps.filter((s) => s.status === "failed").length;

  return (
    <Card>
      <CardHeader
        title={<span className="flex flex-wrap items-center gap-2">
          <span className="max-w-[60ch] truncate" title={plan.goal}>{plan.goal}</span>
          <span className={`rounded-full px-2 py-0.5 text-[11px] ${PLAN_TONE[plan.status]}`}>{plan.status}</span>
        </span>}
        subtitle={`${plan.steps.length} step${plan.steps.length === 1 ? "" : "s"} · ${pending} pending${failed ? ` · ${failed} failed` : ""} · ${timeAgo(plan.created_at)}${plan.created_by ? ` · by ${plan.created_by}` : ""}`}
        right={<div className="flex gap-2">
          {plan.status === "active" && (
            <Button size="sm" icon={<Ban />} loading={cancel.isPending} disabled={remove.isPending} onClick={() => cancel.mutate()}>Cancel</Button>
          )}
          <Button size="sm" variant="danger" icon={<Trash2 />} loading={remove.isPending} disabled={cancel.isPending} onClick={() => remove.mutate()}>Delete</Button>
        </div>}
      />
      <ol className="divide-y divide-line">
        {plan.steps.map((step) => <StepRow key={step.id} plan={plan} step={step} />)}
      </ol>
    </Card>
  );
}

function StepRow({ plan, step }: { plan: Plan; step: PlanStep }) {
  const qc = useQueryClient();
  const openEvent = useOpenEvent();
  const [text, setText] = useState(step.text ?? "");
  useEffect(() => setText(step.text ?? ""), [step.id, step.text]);

  const run = useMutation({
    mutationFn: (t?: string) => api.runPlanStep(plan.id, step.id, t),
    onSuccess: () => { invalidateAll(qc); toast.success("Step done"); },
    // A failed run marks the step failed on the server; refetch so Retry/Skip appear.
    onError: (e: Error) => { invalidateAll(qc); toast.error(e.message); },
  });
  const skip = useMutation({
    mutationFn: () => api.skipPlanStep(plan.id, step.id),
    onSuccess: () => { invalidateAll(qc); },
    onError: (e: Error) => { invalidateAll(qc); toast.error(e.message); },
  });

  // Failed steps can be retried (or skipped) through the same run/skip endpoints;
  // without this a plan with one failure could never reach done.
  const editable = (step.status === "pending" || step.status === "failed") && plan.status === "active";
  const withText = step.kind === "reply" || step.kind === "post";

  return (
    <li className="grid gap-2 px-5 py-3.5 text-sm md:grid-cols-[auto_1fr_auto] md:items-start">
      <div className="flex items-center gap-2 pt-0.5">
        <span className="text-xs text-ink-3">#{step.idx + 1}</span>
        <span className="rounded-full bg-accent/12 px-2 py-0.5 text-[11px] text-accent">{KIND_LABEL[step.kind]}</span>
        <span className={`rounded-full px-2 py-0.5 text-[11px] ${STEP_TONE[step.status]}`}>{step.status}</span>
      </div>
      <div className="min-w-0 space-y-1.5">
        {step.reason && <p className="text-xs text-ink-3">{step.reason}</p>}
        {step.event_id != null && (
          <button className="text-xs text-accent hover:underline" onClick={() => openEvent(step.event_id!)}>
            open event #{step.event_id}
          </button>
        )}
        {withText && editable ? (
          <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={2000}
            aria-label="Step text" className="font-mono text-[13px] leading-6" />
        ) : withText && step.text ? (
          <p className="whitespace-pre-wrap rounded-lg bg-panel-2/60 px-3 py-2 text-ink-2">{step.text}</p>
        ) : null}
        {step.error && <p className="text-xs text-critical">{step.error}</p>}
      </div>
      {editable && (
        <div className="flex gap-2 md:flex-col">
          <Button size="sm" variant="primary" icon={step.status === "failed" ? <RotateCcw /> : <Play />}
            loading={run.isPending} disabled={skip.isPending || (withText && !text.trim())}
            onClick={() => run.mutate(withText ? text : undefined)}>
            {step.status === "failed" ? "Retry" : "Run"}
          </Button>
          <Button size="sm" icon={<SkipForward />} loading={skip.isPending} disabled={run.isPending}
            onClick={() => skip.mutate()}>Skip</Button>
        </div>
      )}
    </li>
  );
}
