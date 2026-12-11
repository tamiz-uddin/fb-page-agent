import { useCallback, useEffect, useState } from "react";
import { api, setUnauthorizedHandler } from "./api";
import { EventDrawer } from "./components/EventDrawer";
import { Layout, type Route } from "./components/Layout";
import { LiveProvider } from "./live";
import { ActivityPage } from "./pages/ActivityPage";
import { InboxPage } from "./pages/Inbox";
import { KnowledgePage } from "./pages/Knowledge";
import { Login } from "./pages/Login";
import { Overview } from "./pages/Overview";
import { PlaygroundPage } from "./pages/Playground";
import { SettingsPage } from "./pages/SettingsPage";

const ROUTES: Route[] = ["/", "/inbox", "/activity", "/knowledge", "/playground", "/settings"];
const toRoute = (p: string): Route => (ROUTES.includes(p as Route) ? (p as Route) : "/");

export default function App() {
  const [user, setUser] = useState<string | null | undefined>(undefined); // undefined = checking
  const [route, setRoute] = useState<Route>(() => toRoute(location.pathname));
  const [openId, setOpenId] = useState<number | null>(null);

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null));
    api.me().then((r) => setUser(r.user)).catch(() => setUser(null));
    const onPop = () => setRoute(toRoute(location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const navigate = useCallback((r: Route) => {
    if (r !== location.pathname) history.pushState(null, "", r);
    setRoute(r);
  }, []);

  if (user === undefined) return <div className="grid h-full place-items-center text-sm text-ink-3">Loading…</div>;
  if (user === null) return <Login onLogin={setUser} />;

  const logout = async () => {
    await api.logout().catch(() => {});
    setUser(null);
  };

  return (
    <LiveProvider>
      <Layout route={route} navigate={navigate} user={user} onLogout={logout}>
        {route === "/" && <Overview onOpen={setOpenId} navigate={navigate} />}
        {route === "/inbox" && <InboxPage onOpen={setOpenId} />}
        {route === "/activity" && <ActivityPage onOpen={setOpenId} />}
        {route === "/knowledge" && <KnowledgePage />}
        {route === "/playground" && <PlaygroundPage />}
        {route === "/settings" && <SettingsPage />}
      </Layout>
      <EventDrawer eventId={openId} onClose={() => setOpenId(null)} />
    </LiveProvider>
  );
}
