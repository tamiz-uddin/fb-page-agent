import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, type ReactNode } from "react";
import { api, ApiError, setUnauthorizedHandler } from "./api";
import { keys } from "./queries";

interface AuthState {
  user: string | null | undefined; // undefined while checking
  signedIn: (user: string) => void;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const me = useQuery({
    queryKey: keys.me,
    queryFn: async () => {
      try {
        return (await api.me()).user;
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    retry: false,
    staleTime: Infinity,
  });

  useEffect(() => setUnauthorizedHandler(() => qc.setQueryData(keys.me, null)), [qc]);

  const signedIn = useCallback((user: string) => qc.setQueryData(keys.me, user), [qc]);
  const logout = useCallback(async () => {
    await api.logout().catch(() => {});
    qc.clear();
    qc.setQueryData(keys.me, null);
  }, [qc]);

  const user = me.isError ? null : me.data;
  return <AuthContext.Provider value={{ user, signedIn, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
