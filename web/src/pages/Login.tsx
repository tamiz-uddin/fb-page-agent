import { ArrowLeft, ArrowRight, KeyRound, Lock, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import { Alert } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export function Login() {
  const { signedIn } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"password" | "code">("password");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const { user } = await api.login(username, password, step === "code" ? code : undefined);
      signedIn(user);
    } catch (err) {
      if (err instanceof ApiError && err.message === "two_factor_required") {
        setStep("code");
      } else if (step === "code" && err instanceof ApiError && err.status === 401) {
        setError(err.message);
        setCode("");
      } else {
        setError(err instanceof Error ? err.message : "Sign-in failed");
        setPassword("");
        setCode("");
        setStep("password");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app-glow relative grid min-h-dvh place-items-center overflow-hidden px-4 py-6">
      <div aria-hidden className="pointer-events-none absolute inset-0 [background-image:radial-gradient(var(--line)_1px,transparent_1px)] [background-size:22px_22px] [mask-image:radial-gradient(ellipse_at_center,black_20%,transparent_70%)]" />
      <div className="relative w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center text-center">
          <div className="relative grid size-12 place-items-center rounded-2xl bg-gradient-to-br from-accent to-violet shadow-pop">
            <svg viewBox="0 0 32 32" className="size-7" aria-hidden><path d="M8 11h16M8 16h11M8 21h7" stroke="white" strokeWidth="2.6" strokeLinecap="round" /></svg>
            <span className="absolute inset-0 rounded-2xl ring-1 ring-inset ring-white/20" />
          </div>
          <h1 className="mt-5 text-xl font-semibold tracking-tight">Sign in to Page Agent</h1>
          <p className="mt-1 text-sm text-ink-3">Your social media assistant</p>
        </div>
        <form onSubmit={submit} className="space-y-4 rounded-2xl border border-line bg-panel/80 p-5 shadow-pop backdrop-blur-xl sm:p-6">
          {step === "password" ? (
            <>
              <div className="space-y-1.5">
                <Label htmlFor="username">Username</Label>
                <Input id="username" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required autoFocus className="h-10" />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="password">Password</Label>
                <Input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required className="h-10" />
              </div>
            </>
          ) : (
            <div className="space-y-3">
              <div className="flex items-start gap-3 rounded-xl border border-line bg-panel-2/60 p-3">
                <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-accent/12 text-accent"><KeyRound className="size-4" /></span>
                <p className="text-xs leading-relaxed text-ink-2">
                  Enter the 6-digit code from your authenticator app. Lost your phone? Use one of your recovery codes instead.
                </p>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="code">Verification code</Label>
                <Input id="code" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code"
                  inputMode="text" maxLength={20} required autoFocus placeholder="123456"
                  className="h-11 text-center font-mono text-lg tracking-[0.3em]" />
              </div>
            </div>
          )}
          {error && <Alert icon={<Lock />}>{error}</Alert>}
          <Button type="submit" variant="primary" size="lg" loading={busy} className="w-full">
            {step === "code" ? "Verify" : "Sign in"}{!busy && <ArrowRight className="size-4" />}
          </Button>
          {step === "code" && (
            <button type="button" onClick={() => { setStep("password"); setCode(""); setPassword(""); setError(null); }}
              className="mx-auto flex min-h-9 items-center gap-1 px-2 text-xs text-ink-3 hover:text-ink">
              <ArrowLeft className="size-3.5" />Use a different account
            </button>
          )}
        </form>
        <p className="mt-6 flex items-center justify-center gap-1.5 text-xs text-ink-3">
          <ShieldCheck className="size-3.5" />Five wrong attempts lock sign-in for 15 minutes
        </p>
      </div>
    </div>
  );
}
