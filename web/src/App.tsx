import { RouterProvider } from "@tanstack/react-router";
import { Toaster } from "@/components/ui/toaster";
import { AuthProvider, useAuth } from "@/lib/auth";
import { LiveProvider } from "@/lib/live";
import { Login } from "@/pages/Login";
import { router } from "@/router";

export default function App() {
  return (
    <AuthProvider>
      <Gate />
      <Toaster />
    </AuthProvider>
  );
}

function Gate() {
  const { user } = useAuth();
  if (user === undefined) {
    return (
      <div className="grid h-full place-items-center">
        <span className="size-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" aria-label="Loading" />
      </div>
    );
  }
  if (user === null) return <Login />;
  return (
    <LiveProvider>
      <RouterProvider router={router} />
    </LiveProvider>
  );
}
