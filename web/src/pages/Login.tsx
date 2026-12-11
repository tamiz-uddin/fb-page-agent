import { ArrowRight, Lock, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import { Alert } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export function Login() {
  const { signedIn } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { user } = await api.login(username, password);
      signedIn(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app-glow relative grid min-h-full place-items-center overflow-hidden px-4 py-10">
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
        <form onSubmit={submit} className="space-y-4 rounded-2xl border border-line bg-panel/80 p-6 shadow-pop backdrop-blur-xl">
          <div className="space-y-1.5">
            <Label htmlFor="username">Username</Label>
            <Input id="username" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required autoFocus className="h-10" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="password">Password</Label>
            <Input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required className="h-10" />
          </div>
          {error && <Alert icon={<Lock />}>{error}</Alert>}
          <Button type="submit" variant="primary" size="lg" loading={busy} className="w-full">
            Sign in{!busy && <ArrowRight className="size-4" />}
          </Button>
        </form>
        <p className="mt-6 flex items-center justify-center gap-1.5 text-xs text-ink-3">
          <ShieldCheck className="size-3.5" />Five wrong attempts lock sign-in for 15 minutes
        </p>
      </div>
    </div>
  );
}
