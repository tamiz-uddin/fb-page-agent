import { LogIn } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Button } from "../components/ui";

export function Login({ onLogin }: { onLogin: (user: string) => void }) {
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
      onLogin(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-full place-items-center bg-[radial-gradient(ellipse_at_top,rgba(59,130,246,0.12),transparent_60%)] px-4">
      <form onSubmit={submit} className="w-full max-w-sm rounded-2xl border border-line bg-panel p-7 shadow-2xl">
        <div className="mb-6 flex items-center gap-3">
          <div className="grid size-10 place-items-center rounded-xl bg-accent">
            <svg viewBox="0 0 32 32" className="size-6" aria-hidden><path d="M8 11h16M8 16h11M8 21h7" stroke="white" strokeWidth="2.6" strokeLinecap="round" /></svg>
          </div>
          <div>
            <h1 className="text-lg font-semibold">Page Agent</h1>
            <p className="text-xs text-ink-3">Sign in to the dashboard</p>
          </div>
        </div>
        <label className="block text-xs font-medium text-ink-2">
          Username
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required autoFocus
            className="mt-1.5 h-10 w-full rounded-lg border border-line bg-panel-2 px-3 text-sm text-ink outline-none focus:border-accent" />
        </label>
        <label className="mt-4 block text-xs font-medium text-ink-2">
          Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required
            className="mt-1.5 h-10 w-full rounded-lg border border-line bg-panel-2 px-3 text-sm text-ink outline-none focus:border-accent" />
        </label>
        {error && <p role="alert" className="mt-4 rounded-lg bg-critical/10 px-3 py-2 text-xs text-[#f07172] ring-1 ring-critical/30">{error}</p>}
        <Button type="submit" variant="primary" loading={busy} className="mt-6 h-10 w-full" icon={<LogIn className="size-4" />}>Sign in</Button>
      </form>
    </div>
  );
}
